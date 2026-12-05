from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.permissions import is_store_owner, is_store_staff
from catalog.models import ProductVariant

from .models import Inventory, StockMovement


THREE_DECIMAL_PLACES = Decimal("0.001")
MAX_STOCK_QUANTITY = Decimal("999999999.999")


def _require_inventory_permission(user):
    if not (
        is_store_owner(user)
        or is_store_staff(user)
    ):
        raise PermissionDenied(
            "You do not have permission to manage inventory."
        )


def _validate_quantity(value, *, allow_zero=False):
    if isinstance(value, (bool, float)):
        raise ValidationError("Invalid quantity.")

    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Invalid quantity.")

    if not quantity.is_finite():
        raise ValidationError("Invalid quantity.")

    if quantity < 0 or (not allow_zero and quantity == 0):
        raise ValidationError("Quantity must be positive.")

    if quantity != quantity.quantize(THREE_DECIMAL_PLACES):
        raise ValidationError(
            "Quantity supports up to 3 decimal places."
        )

    if quantity >= Decimal("1000000000"):
        raise ValidationError("Quantity is too large.")

    return quantity


@transaction.atomic
def change_stock(
    *,
    variant_id,
    quantity,
    movement_type,
    reason,
    user,
    reference="",
):
    _require_inventory_permission(user)

    if not isinstance(reason, str) or not reason.strip():
        raise ValidationError("A movement reason is required.")

    if not isinstance(reference, str):
        raise ValidationError("Invalid movement reference.")
    reference = reference.strip()
    if len(reference) > 100:
        raise ValidationError(
            "Movement reference cannot exceed 100 characters."
        )

    if movement_type not in StockMovement.MovementType.values:
        raise ValidationError("Invalid movement type.")

    quantity = _validate_quantity(
        quantity,
        allow_zero=(movement_type == StockMovement.MovementType.ADJUSTMENT),
    )

    variant = (
        ProductVariant.objects.select_for_update()
        .filter(pk=variant_id)
        .first()
    )

    if variant is None:
        raise ValidationError("Product variant does not exist.")

    inventory, _ = Inventory.objects.get_or_create(
        variant=variant,
        defaults={"quantity": Decimal("0.000")},
    )

    inventory = Inventory.objects.select_for_update().get(
        pk=inventory.pk
    )

    before = inventory.quantity
    reserved_before = inventory.reserved_quantity

    if movement_type == StockMovement.MovementType.ADDITION:
        after = before + quantity

    elif movement_type == StockMovement.MovementType.REMOVAL:
        after = before - quantity

        if after < 0:
            raise ValidationError(
                "Insufficient stock for this removal."
            )

        if after < reserved_before:
            raise ValidationError(
                "Cannot remove reserved stock. "
                "Release the reservation first."
            )

    else:
        after = quantity

        if after < reserved_before:
            raise ValidationError(
                "Adjustment would make actual stock less than "
                "the reserved quantity."
            )

    if after > MAX_STOCK_QUANTITY:
        raise ValidationError("Resulting stock quantity is too large.")

    inventory.quantity = after
    inventory.save(update_fields=["quantity", "updated_at"])

    movement = StockMovement.objects.create(
        variant=variant,
        movement_type=movement_type,
        quantity_before=before,
        quantity_after=after,
        reserved_before=reserved_before,
        reserved_after=reserved_before,
        reason=reason,
        reference=reference,
        created_by=user,
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=user,
        action=(
            AuditLog.Action.RESTOCK
            if movement_type == StockMovement.MovementType.ADDITION
            else AuditLog.Action.OTHER
        ),
        entity="inventory.StockMovement",
        entity_id=movement.pk,
        summary=(
            f"movement_type={movement_type} "
            f"quantity={quantity} variant={variant_id}"
        ),
    )

    return inventory, movement




@transaction.atomic
def update_low_stock_threshold(*, variant_id, threshold, user):
    _require_inventory_permission(user)

    if isinstance(threshold, (bool, float)):
        raise ValidationError("Invalid stock threshold.")

    try:
        threshold = Decimal(str(threshold))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Invalid stock threshold.")

    if not threshold.is_finite() or threshold < 0:
        raise ValidationError("Stock threshold cannot be negative.")

    try:
        normalized_threshold = threshold.quantize(THREE_DECIMAL_PLACES)
    except InvalidOperation:
        raise ValidationError("Invalid stock threshold.")

    if threshold != normalized_threshold:
        raise ValidationError(
            "Stock threshold supports up to 3 decimal places."
        )

    if threshold > MAX_STOCK_QUANTITY:
        raise ValidationError("Stock threshold is too large.")

    variant = (
        ProductVariant.objects.select_for_update()
        .filter(pk=variant_id)
        .first()
    )

    if variant is None:
        raise ValidationError("Product variant does not exist.")

    inventory, _ = Inventory.objects.get_or_create(
        variant=variant,
        defaults={
            "quantity": Decimal("0.000"),
            "low_stock_threshold": Decimal("0.000"),
        },
    )

    inventory = Inventory.objects.select_for_update().get(
        pk=inventory.pk
    )

    inventory.low_stock_threshold = normalized_threshold
    inventory.save(update_fields=["low_stock_threshold", "updated_at"])

    return inventory


def _normalize_quantities(variant_quantities):
    """
    Validate and aggregate (variant_id, quantity) pairs by variant id.

    Duplicate variant ids are summed so validation and reservation operate on
    the total requested quantity per variant (prevents partial/over-reservation
    and IntegrityError from duplicate rows).
    """

    totals = {}

    for variant_id, quantity in variant_quantities:
        if (
            not isinstance(variant_id, int)
            or isinstance(variant_id, bool)
            or variant_id <= 0
        ):
            raise ValidationError("Invalid variant for stock reservation.")

        normalized_quantity = _validate_quantity(quantity)

        totals[variant_id] = (
            totals.get(variant_id, Decimal("0.000"))
            + normalized_quantity
        )

    return sorted(totals.items())


def _lock_inventories(variant_ids):
    """Lock and return inventory rows keyed by variant id (ordered)."""

    return {
        inventory.variant_id: inventory
        for inventory in (
            Inventory.objects
            .select_for_update()
            .filter(variant_id__in=variant_ids)
            .order_by("variant_id")
        )
    }


@transaction.atomic
def reserve_stock(*, variant_quantities, user, reference=""):
    """
    Reserve stock for an order without changing the actual quantity.

    Available = quantity - reserved_quantity. Raises ValidationError if any
    requested quantity exceeds the available amount. All reservations are
    applied atomically; a failure leaves no partial reservation.
    """

    normalized = _normalize_quantities(variant_quantities)

    if not normalized:
        return []

    inventory_map = _lock_inventories([vid for vid, _ in normalized])

    for variant_id, quantity in normalized:
        inventory = inventory_map.get(variant_id)

        # A product variant without an inventory record is not sellable.
        if inventory is None:
            raise ValidationError(
                "Product variant has no inventory record and "
                "cannot be sold."
            )

        available = inventory.quantity - inventory.reserved_quantity

        if quantity > available:
            raise ValidationError(
                "Insufficient available stock to reserve the "
                "requested quantity."
            )

    reserved = []

    for variant_id, quantity in normalized:
        inventory = inventory_map[variant_id]

        reserved_before = inventory.reserved_quantity

        inventory.reserved_quantity = reserved_before + quantity
        inventory.save(
            update_fields=["reserved_quantity", "updated_at"]
        )

        StockMovement.objects.create(
            variant_id=variant_id,
            movement_type=StockMovement.MovementType.RESERVATION,
            quantity_before=inventory.quantity,
            quantity_after=inventory.quantity,
            reserved_before=reserved_before,
            reserved_after=inventory.reserved_quantity,
            reason="Stock reservation for order",
            reference=reference,
            created_by=user,
        )

        reserved.append((variant_id, quantity))

    return reserved


@transaction.atomic
def deduct_stock(*, variant_quantities, user, reference=""):
    """
    Deduct reserved stock from the actual quantity (on DELIVERED).

    For each variant the reserved quantity is reduced by the same amount and
    the actual quantity is decreased. Requires an existing reservation equal
    to or greater than the deducted quantity, which makes repeated calls fail
    safely instead of double-deducting.
    """

    normalized = _normalize_quantities(variant_quantities)

    if not normalized:
        return []

    inventory_map = _lock_inventories([vid for vid, _ in normalized])

    for variant_id, quantity in normalized:
        inventory = inventory_map.get(variant_id)

        if inventory is None:
            raise ValidationError(
                "Reservation not found for stock deduction."
            )

        if inventory.reserved_quantity < quantity:
            raise ValidationError(
                "Reservation not found for stock deduction."
            )

    for variant_id, quantity in normalized:
        inventory = inventory_map[variant_id]
        actual_before = inventory.quantity
        reserved_before = inventory.reserved_quantity

        inventory.quantity = actual_before - quantity
        inventory.reserved_quantity = reserved_before - quantity
        inventory.save(
            update_fields=[
                "quantity",
                "reserved_quantity",
                "updated_at",
            ]
        )

        StockMovement.objects.create(
            variant_id=variant_id,
            movement_type=StockMovement.MovementType.DEDUCTION,
            quantity_before=actual_before,
            quantity_after=inventory.quantity,
            reserved_before=reserved_before,
            reserved_after=inventory.reserved_quantity,
            reason="Stock deduction on delivery",
            reference=reference,
            created_by=user,
        )

    return normalized


@transaction.atomic
def release_stock(*, variant_quantities, user, reference=""):
    """
    Release a reservation without touching the actual quantity (on
    CANCELLED/REJECTED). Requires an existing reservation equal to or greater
    than the released quantity, so repeated calls fail safely.
    """

    normalized = _normalize_quantities(variant_quantities)

    if not normalized:
        return []

    inventory_map = _lock_inventories([vid for vid, _ in normalized])

    for variant_id, quantity in normalized:
        inventory = inventory_map.get(variant_id)

        if inventory is None:
            raise ValidationError(
                "Reservation not found for stock release."
            )

        if inventory.reserved_quantity < quantity:
            raise ValidationError(
                "Reservation not found for stock release."
            )

    for variant_id, quantity in normalized:
        inventory = inventory_map[variant_id]
        reserved_before = inventory.reserved_quantity

        inventory.reserved_quantity = reserved_before - quantity
        inventory.save(
            update_fields=["reserved_quantity", "updated_at"]
        )

        StockMovement.objects.create(
            variant_id=variant_id,
            movement_type=StockMovement.MovementType.RELEASE,
            quantity_before=inventory.quantity,
            quantity_after=inventory.quantity,
            reserved_before=reserved_before,
            reserved_after=inventory.reserved_quantity,
            reason="Reservation release on order cancellation",
            reference=reference,
            created_by=user,
        )

    return normalized
