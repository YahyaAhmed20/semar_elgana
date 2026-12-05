import logging
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from cart.models import Cart, CartItem
from catalog.models import ProductVariant
from catalog.selectors import get_product_queryset
from inventory.models import Inventory
from inventory.services import (
    deduct_stock,
    release_stock,
    reserve_stock,
)

from accounts.models import User
from accounts.permissions import (
    is_customer,
    is_store_owner,
    is_store_staff,
)
from customers.models import Address
from delivery.models import DeliveryZone

from .models import (
    Order,
    OrderItem,
    OrderSequence,
    OrderStatusHistory,
)

logger = logging.getLogger(__name__)


def _calculate_line_total(unit_price, quantity):
    return (unit_price * quantity).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def _variant_quantities(items):
    """Build (variant_id, quantity) pairs from order/cart items."""

    return [
        (item.variant_id, item.quantity)
        for item in items
        if item.variant_id is not None
    ]


@transaction.atomic
def generate_order_number():
    """
    Generate a unique daily order number.

    Format: SEM-YYYYMMDD-00001
    """

    today = timezone.localdate()

    sequence, _ = OrderSequence.objects.get_or_create(
        date=today,
        defaults={"last_number": 0},
    )

    sequence = OrderSequence.objects.select_for_update().get(
        pk=sequence.pk
    )

    sequence.last_number += 1
    sequence.save(update_fields=["last_number"])

    return f"SEM-{today:%Y%m%d}-{sequence.last_number:05d}"


def _get_locked_customer(user):
    """
    Lock the customer record and validate its current role.
    """
    if not user or not user.is_authenticated:
        raise PermissionDenied("يجب تسجيل الدخول لإتمام الطلب.")

    locked_user = (
        User.objects.select_for_update()
        .filter(pk=user.pk)
        .first()
    )

    if locked_user is None or not is_customer(locked_user):
        raise PermissionDenied(
            "هذا الحساب غير مصرح له بإتمام الطلبات."
        )

    return locked_user


def _get_locked_address(*, customer, address_id):
    """
    Retrieve and lock an active address owned by the customer,
    together with its delivery zone.
    """

    if (
        not isinstance(address_id, int)
        or isinstance(address_id, bool)
        or address_id <= 0
    ):
        raise ValidationError({
            "address_id": "يرجى اختيار عنوان توصيل صحيح."
        })

    address = (
        Address.objects.select_for_update()
        .filter(
            pk=address_id,
            user=customer,
            is_active=True,
        )
        .first()
    )

    if address is None:
        raise ValidationError(
            "العنوان غير موجود أو غير نشط أو لا يتبع حسابك."
        )

    if address.delivery_zone_id is None:
        return address, None

    delivery_zone = (
        DeliveryZone.objects.select_for_update()
        .filter(
            pk=address.delivery_zone_id,
            is_active=True,
        )
        .first()
    )

    return address, delivery_zone


def _get_locked_cart_items(*, customer):
    """
    Lock the customer's active cart and its items/variants.
    Validate availability and calculate the subtotal
    using current database prices.
    """

    cart = (
        Cart.objects.select_for_update()
        .filter(
            user=customer,
            status=Cart.Status.ACTIVE,
        )
        .first()
    )

    if cart is None:
        raise ValidationError("لا توجد سلة مشتريات نشطة.")

    initial_items = list(
        CartItem.objects.filter(cart=cart)
        .only("id", "variant_id", "quantity")
        .order_by("pk")
    )

    if not initial_items:
        raise ValidationError("سلة المشتريات فارغة.")

    variant_ids = {item.variant_id for item in initial_items}

    variants = list(
        ProductVariant.objects.select_for_update()
        .filter(pk__in=variant_ids)
        .select_related("product", "product__category")
        .order_by("pk")
    )

    variant_map = {
        variant.pk: variant
        for variant in variants
    }

    inventory_map = {
        inventory.variant_id: inventory
        for inventory in (
            Inventory.objects.select_for_update()
            .filter(variant_id__in=variant_ids)
            .only("variant_id", "quantity")
        )
    }

    if len(variant_map) != len(variant_ids):
        raise ValidationError(
            "أحد خيارات المنتجات في السلة لم يعد موجودًا."
        )

    items = list(
        CartItem.objects.select_for_update()
        .filter(cart=cart)
        .order_by("pk")
    )

    visible_variant_ids = set(
        get_product_queryset()
        .filter(variants__pk__in=variant_ids)
        .values_list("variants__pk", flat=True)
    )

    subtotal = Decimal("0.00")

    for item in items:
        variant = variant_map[item.variant_id]

        if (
            not variant.is_available
            or variant.pk not in visible_variant_ids
        ):
            raise ValidationError(
                f"المنتج '{variant.product.name}' "
                "لم يعد متاحًا للبيع. يرجى تحديث السلة."
            )

        item.variant = variant
        item.unit_price = variant.sale_price
        item.line_total = _calculate_line_total(
            item.unit_price,
            item.quantity,
        )

        subtotal += item.line_total

    return cart, items, subtotal, inventory_map


def _calculate_order_totals(*, subtotal, delivery_zone=None):
    """
    Calculate order totals.

    Delivery fees are NOT computed automatically: the order is recorded with
    the products subtotal only, and the final total (including any delivery
    fee) is agreed with the customer by store staff before confirmation.
    No minimum-order enforcement at checkout.
    """

    discount_total = Decimal("0.00")
    delivery_fee = Decimal("0.00")
    grand_total = subtotal + delivery_fee

    return {
        "subtotal": subtotal,
        "discount_total": discount_total,
        "delivery_fee": delivery_fee,
        "grand_total": grand_total,
    }


@transaction.atomic
def checkout(*, user, address_id, customer_notes=""):
    """
    Create an order from the customer's active cart.
    All checkout operations are atomic.
    """

    customer = _get_locked_customer(user)

    if isinstance(address_id, bool):
        raise ValidationError("العنوان المحدد غير صحيح.")

    if isinstance(address_id, int):
        pass
    elif isinstance(address_id, str) and address_id.strip().isdecimal():
        address_id = int(address_id.strip())
    else:
        raise ValidationError("العنوان المحدد غير صحيح.")

    if address_id <= 0:
        raise ValidationError("العنوان المحدد غير صحيح.")

    if not isinstance(customer_notes, str):
        raise ValidationError("ملاحظات الطلب غير صحيحة.")

    address, delivery_zone = _get_locked_address(
        customer=customer,
        address_id=address_id,
    )

    cart, cart_items, subtotal, inventory_map = _get_locked_cart_items(
        customer=customer,
    )

    totals = _calculate_order_totals(
        subtotal=subtotal,
        delivery_zone=delivery_zone,
    )

    profile = getattr(customer, "customer_profile", None)

    customer_name = (
        (profile.display_name.strip() if profile else "")
        or customer.get_full_name().strip()
        or customer.email
    )

    order = Order.objects.create(
        order_number=generate_order_number(),
        customer=customer,
        address=address,
        delivery_zone=delivery_zone,

        customer_name=customer_name,
        customer_email=customer.email or "",

        recipient_name=address.recipient_name,
        phone=address.phone,
        address_details=address.address_details,
        landmark=address.landmark,
        delivery_zone_name=delivery_zone.name if delivery_zone else "",

        subtotal=totals["subtotal"],
        discount_total=totals["discount_total"],
        delivery_fee=totals["delivery_fee"],
        grand_total=totals["grand_total"],

        payment_method=Order.PaymentMethod.CASH_ON_DELIVERY,
        status=Order.Status.PENDING,
        customer_notes=customer_notes.strip(),
    )

    order_items = []

    for item in cart_items:
        variant = item.variant
        product = variant.product

        inventory = inventory_map.get(variant.pk)
        stock_quantity = (
            inventory.quantity
            if inventory is not None
            else None
        )
        stock_warning = (
            stock_quantity is not None
            and item.quantity > stock_quantity
        )

        order_items.append(
            OrderItem(
                order=order,
                product=product,
                variant=variant,

                product_name=product.name,
                option_name=variant.option_name,
                quantity_value=variant.quantity_value,
                unit=variant.unit,

                unit_price=item.unit_price,
                cost_price=variant.cost_price,
                quantity=item.quantity,

                discount_amount=Decimal("0.00"),
                line_total=item.line_total,

                stock_quantity_at_order=stock_quantity,
                stock_warning=stock_warning,
            )
        )

    OrderItem.objects.bulk_create(order_items)

    reserved = reserve_stock(
        variant_quantities=_variant_quantities(cart_items),
        user=customer,
        reference=f"order:{order.order_number}",
    )

    order.stock_reserved = bool(reserved)
    order.save(update_fields=["stock_reserved", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order,
        previous_status=None,
        new_status=Order.Status.PENDING,
        performed_by=customer,
        reason="إنشاء الطلب",
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=customer,
        action=AuditLog.Action.CREATE,
        entity="orders.Order",
        entity_id=order.pk,
        summary=f"order_number={order.order_number}",
    )

    try:
        from accounts.models import UserRole
        from notifications.models import Notification
        from notifications.services import create_notification

    except Exception:
        logger.exception(
            "Notifications unavailable; skipping owner notifications "
            "for order %s",
            order.pk,
        )

    else:
        owners = User.objects.filter(
            role=UserRole.STORE_OWNER,
            is_active=True,
        )

        for owner in owners:
            try:
                create_notification(
                    recipient=owner,
                    type=Notification.Type.NEW_ORDER,
                    title="طلب جديد",
                    body=f"تم إنشاء الطلب {order.order_number}",
                    event_key=f"order:{order.pk}:new_order",
                )

            except Exception:
                logger.exception(
                    "Failed to create notification for owner %s "
                    "(order %s)",
                    owner.pk,
                    order.pk,
                )

    try:
        from notifications.services import queue_new_order_telegram

        queue_new_order_telegram(order=order)

    except Exception:
        logger.exception(
            "Failed to queue Telegram delivery for order %s",
            order.pk,
        )

    cart.status = Cart.Status.CONVERTED
    cart.save(update_fields=["status", "updated_at"])

    return order


ORDER_STATUS_TRANSITIONS = {
    Order.Status.PENDING: {
        Order.Status.CONFIRMED,
        Order.Status.OUT_FOR_DELIVERY,
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    },
    Order.Status.CONFIRMED: {
        Order.Status.PREPARING,
        Order.Status.CANCELLED,
    },
    Order.Status.PREPARING: {
        Order.Status.READY,
        Order.Status.CANCELLED,
    },
    Order.Status.READY: {
        Order.Status.OUT_FOR_DELIVERY,
    },
    Order.Status.OUT_FOR_DELIVERY: {
        Order.Status.DELIVERED,
    },
}


@transaction.atomic
def transition_order_status(
    *,
    order_id,
    new_status,
    performed_by,
    reason="",
):
    """
    Safely transition an order to another status.
    Only store owners and store staff can manage order statuses.
    """

    if not (
        is_store_owner(performed_by)
        or is_store_staff(performed_by)
    ):
        raise PermissionDenied(
            "ليس لديك صلاحية إدارة حالات الطلبات."
        )

    if new_status not in Order.Status.values:
        raise ValidationError("حالة الطلب المحددة غير صحيحة.")

    if not isinstance(reason, str):
        raise ValidationError("سبب تغيير الحالة غير صحيح.")

    if new_status == Order.Status.CANCELLED and not reason.strip():
        raise ValidationError("يجب إدخال سبب إلغاء الطلب.")

    order = (
        Order.objects.select_for_update()
        .filter(pk=order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب غير موجود.")

    allowed_transitions = ORDER_STATUS_TRANSITIONS.get(
        order.status,
        set(),
    )

    if new_status not in allowed_transitions:
        raise ValidationError(
            f"لا يمكن نقل الطلب من الحالة "
            f"'{order.status}' إلى '{new_status}'."
        )

    previous_status = order.status

    order.status = new_status
    order.save(update_fields=["status", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order,
        previous_status=previous_status,
        new_status=new_status,
        performed_by=performed_by,
        reason=reason.strip(),
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=performed_by,
        action=(
            AuditLog.Action.CANCEL
            if new_status == Order.Status.CANCELLED
            else AuditLog.Action.STATUS_CHANGE
        ),
        entity="orders.Order",
        entity_id=order.pk,
        summary=(
            f"order_number={order.order_number} "
            f"from={previous_status} to={new_status}"
        ),
    )

    if new_status == Order.Status.DELIVERED:
        if order.stock_reserved:
            deduct_stock(
                variant_quantities=_variant_quantities(
                    order.items.all()
                ),
                user=performed_by,
                reference=f"order:{order.order_number}",
            )
            order.stock_reserved = False
            order.save(
                update_fields=["stock_reserved", "updated_at"]
            )

        # Accrue the developer commission inside the same transaction. The
        # OneToOne order relation keeps this idempotent even if the delivery
        # callback is repeated.
        from commissions.services import accrue_for_order

        accrue_for_order(order=order)

    elif new_status in (
        Order.Status.CANCELLED,
        Order.Status.REJECTED,
    ):
        if order.stock_reserved:
            release_stock(
                variant_quantities=_variant_quantities(
                    order.items.all()
                ),
                user=performed_by,
                reference=f"order:{order.order_number}",
            )
            order.stock_reserved = False
            order.save(
                update_fields=["stock_reserved", "updated_at"]
            )

    return order


CUSTOMER_CANCELLABLE_STATUSES = {
    Order.Status.PENDING,
    Order.Status.CONFIRMED,
    Order.Status.PREPARING,
    Order.Status.READY,
}


@transaction.atomic
def cancel_order_by_customer(*, order_id, customer, reason=""):
    """
    Allow an authenticated customer to cancel their own order.

    The order is locked with select_for_update, the status is set to
    CANCELLED and an OrderStatusHistory entry is created in the same
    transaction. The order is never deleted.
    """

    if not is_customer(customer):
        raise PermissionDenied("ليس لديك صلاحية إلغاء الطلب.")

    if not isinstance(reason, str):
        raise ValidationError("سبب الإلغاء غير صحيح.")

    order = (
        Order.objects.select_for_update()
        .filter(pk=order_id, customer=customer)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب غير موجود.")

    if order.status not in CUSTOMER_CANCELLABLE_STATUSES:
        raise ValidationError(
            f"لا يمكن إلغاء الطلب من الحالة '{order.status}'."
        )

    previous_status = order.status

    order.status = Order.Status.CANCELLED
    order.save(update_fields=["status", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order,
        previous_status=previous_status,
        new_status=Order.Status.CANCELLED,
        performed_by=customer,
        reason=reason.strip() or "إلغاء الطلب من قبل العميل",
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=customer,
        action=AuditLog.Action.CANCEL,
        entity="orders.Order",
        entity_id=order.pk,
        summary=(
            f"order_number={order.order_number} "
            f"reason={reason.strip() or 'customer_cancel'}"
        ),
    )

    if order.stock_reserved:
        release_stock(
            variant_quantities=_variant_quantities(order.items.all()),
            user=customer,
            reference=f"order:{order.order_number}",
        )
        order.stock_reserved = False
        order.save(update_fields=["stock_reserved", "updated_at"])

    return order