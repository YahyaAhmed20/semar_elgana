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

    if movement_type == StockMovement.MovementType.ADDITION:
        after = before + quantity

    elif movement_type == StockMovement.MovementType.REMOVAL:
        after = before - quantity

        if after < 0:
            raise ValidationError(
                "Insufficient stock for this removal."
            )

    else:
        after = quantity

    if after > MAX_STOCK_QUANTITY:
        raise ValidationError("Resulting stock quantity is too large.")

    inventory.quantity = after
    inventory.save(update_fields=["quantity", "updated_at"])

    movement = StockMovement.objects.create(
        variant=variant,
        movement_type=movement_type,
        quantity_before=before,
        quantity_after=after,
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
