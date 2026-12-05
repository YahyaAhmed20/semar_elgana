from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.models import User
from accounts.permissions import is_customer
from catalog.models import ProductVariant
from catalog.selectors import get_product_queryset
from inventory.models import Inventory

from .models import Cart, CartItem
from .selectors import get_active_cart


def _require_customer(user):
    if not is_customer(user):
        raise PermissionDenied(
            "يجب تسجيل الدخول بحساب عميل لاستخدام سلة المشتريات."
        )


THREE_DECIMAL_PLACES = Decimal("0.001")


def _calculate_line_total(unit_price, quantity):
    return (unit_price * quantity).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def _validate_positive_quantity(value, field_name="quantity"):
    if isinstance(value, (bool, float)):
        raise ValidationError({
            field_name: "Invalid quantity."
        })

    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({
            field_name: "Invalid quantity."
        })

    if not quantity.is_finite() or quantity <= 0:
        raise ValidationError({
            field_name: "Quantity must be positive."
        })

    if quantity >= Decimal("1000000000"):
        raise ValidationError({
            field_name: "Quantity is too large."
        })

    try:
        if quantity != quantity.quantize(THREE_DECIMAL_PLACES):
            raise ValidationError({
                field_name: "Quantity supports up to 3 decimal places."
            })
    except InvalidOperation:
        raise ValidationError({
            field_name: "Invalid quantity."
        })

    return quantity


def _get_or_create_active_cart(locked_user):
    cart = (
        Cart.objects.select_for_update()
        .filter(
            user=locked_user,
            status=Cart.Status.ACTIVE,
        )
        .first()
    )

    if cart is None:
        cart = Cart.objects.create(
            user=locked_user,
            status=Cart.Status.ACTIVE,
        )

    return cart


def _get_available_variant(variant_id):
    if (
        not isinstance(variant_id, int)
        or isinstance(variant_id, bool)
        or variant_id <= 0
    ):
        raise ValidationError({
            "variant_id": "خيار المنتج غير صالح."
        })

    variant = (
        ProductVariant.objects.select_for_update()
        .select_related("product")
        .filter(pk=variant_id)
        .first()
    )

    if variant is None:
        raise ValidationError({
            "variant_id": "خيار المنتج غير موجود."
        })

    if not variant.is_available:
        raise ValidationError(
            "خيار المنتج غير متاح للبيع حاليًا."
        )

    visible_variant = (
        get_product_queryset()
        .filter(
            pk=variant.product_id,
            variants__pk=variant.pk,
        )
        .exists()
    )

    if not visible_variant:
        raise ValidationError(
            "المنتج غير منشور أو غير متاح للبيع حاليًا."
        )

    return variant


@transaction.atomic
def add_item(*, user, variant_id, quantity=1):
    _require_customer(user)
    quantity = _validate_positive_quantity(quantity)

    locked_user = User.objects.select_for_update().get(
        pk=user.pk
    )

    cart = _get_or_create_active_cart(locked_user)
    variant = _get_available_variant(variant_id)

    item = (
        CartItem.objects.select_for_update()
        .filter(cart=cart, variant=variant)
        .first()
    )

    if item is None:
        item = CartItem.objects.create(
            cart=cart,
            variant=variant,
            quantity=quantity,
        )
    else:
        item.quantity += quantity
        item.save(update_fields=["quantity", "updated_at"])

    cart.save(update_fields=["updated_at"])

    return item


@transaction.atomic
def update_item_quantity(*, user, item_id, quantity):
    _require_customer(user)
    quantity = _validate_positive_quantity(quantity)

    locked_user = User.objects.select_for_update().get(
        pk=user.pk
    )

    cart = (
        Cart.objects.select_for_update()
        .filter(
            user=locked_user,
            status=Cart.Status.ACTIVE,
        )
        .first()
    )

    if cart is None:
        raise ValidationError("لا توجد سلة مشتريات نشطة.")

    item = (
        CartItem.objects.select_for_update()
        .filter(pk=item_id, cart=cart)
        .first()
    )

    if item is None:
        raise PermissionDenied(
            "عنصر السلة غير موجود أو لا تملك صلاحية تعديله."
        )

    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])

    cart.save(update_fields=["updated_at"])

    return item


@transaction.atomic
def remove_item(*, user, item_id):
    _require_customer(user)

    locked_user = User.objects.select_for_update().get(
        pk=user.pk
    )

    cart = (
        Cart.objects.select_for_update()
        .filter(
            user=locked_user,
            status=Cart.Status.ACTIVE,
        )
        .first()
    )

    if cart is None:
        raise ValidationError("لا توجد سلة مشتريات نشطة.")

    item = (
        CartItem.objects.select_for_update()
        .filter(pk=item_id, cart=cart)
        .first()
    )

    if item is None:
        raise PermissionDenied(
            "عنصر السلة غير موجود أو لا تملك صلاحية حذفه."
        )

    item.delete()
    cart.save(update_fields=["updated_at"])

    return True


def get_cart_summary(*, user):
    """
    Calculate the cart subtotal using current database prices.
    Unavailable products remain visible but are excluded
    from the purchasable subtotal.
    """

    _require_customer(user)

    cart = get_active_cart(user=user)

    if cart is None:
        return {
            "cart": None,
            "items": [],
            "available_items": [],
            "unavailable_items": [],
            "stock_warning_items": [],
            "has_stock_warning": False,
            "subtotal": Decimal("0.00"),
            "available_quantity": 0,
        }

    cart_variant_ids = [
        item.variant_id
        for item in cart.loaded_items
    ]

    visible_variant_ids = set()

    if cart_variant_ids:
        visible_variant_ids = set(
            get_product_queryset()
            .filter(variants__pk__in=cart_variant_ids)
            .values_list("variants__pk", flat=True)
        )

    available_items = []
    unavailable_items = []
    stock_warning_items = []
    subtotal = Decimal("0.00")
    available_quantity = Decimal("0.000")

    for item in cart.loaded_items:
        variant = item.variant

        is_available = (
            variant.is_available
            and variant.pk in visible_variant_ids
        )

        item.is_available_for_purchase = is_available

        item.stock_quantity = None
        item.stock_warning = False

        if is_available:
            try:
                inventory = variant.inventory
            except Inventory.DoesNotExist:
                inventory = None

            if inventory is not None:
                available = (
                    inventory.quantity - inventory.reserved_quantity
                )
                item.stock_quantity = available
                item.stock_warning = (
                    item.quantity > available
                )

            if item.stock_warning:
                stock_warning_items.append(item)

        if is_available:
            item.unit_price = variant.sale_price
            item.line_total = _calculate_line_total(
                variant.sale_price,
                item.quantity,
            )

            subtotal += item.line_total
            available_quantity += item.quantity

            available_items.append(item)
        else:
            item.unit_price = None
            item.line_total = None

            unavailable_items.append(item)

    return {
        "cart": cart,
        "items": cart.loaded_items,
        "available_items": available_items,
        "unavailable_items": unavailable_items,
        "stock_warning_items": stock_warning_items,
        "has_stock_warning": bool(stock_warning_items),
        "subtotal": subtotal,
        "available_quantity": available_quantity,
    }