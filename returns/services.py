from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import (
    Case,
    DecimalField,
    F,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.permissions import is_customer, is_store_owner, is_store_staff
from catalog.models import ProductVariant
from inventory.models import StockMovement
from inventory.services import change_stock
from orders.models import Order, OrderItem

from .models import (
    ReturnInspection,
    ReturnInspectionItem,
    ReturnItem,
    ReturnReceipt,
    ReturnReceiptItem,
    ReturnRequest,
    ReturnRestockMovement,
    Refund,
)


def _validate_positive_quantity(value):
    if isinstance(value, (bool, float)):
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© ØºÙŠØ± ØµØ§Ù„Ø­Ø©.")

    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© ØºÙŠØ± ØµØ§Ù„Ø­Ø©.")

    if not quantity.is_finite() or quantity <= 0:
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© ÙŠØ¬Ø¨ Ø£Ù† ØªÙƒÙˆÙ† Ø£ÙƒØ¨Ø± Ù…Ù† ØµÙØ±.")

    try:
        quantized = quantity.quantize(Decimal("0.001"))
    except InvalidOperation:
        raise ValidationError("الكمية غير صالحة.")

    if quantity != quantized:
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© ØªØ¯Ø¹Ù… Ø­ØªÙ‰ 3 Ù…Ù†Ø§Ø²Ù„ Ø¹Ø´Ø±ÙŠØ©.")

    return quantity


def _validate_money_amount(value):
    if isinstance(value, (bool, float)):
        raise ValidationError("المبلغ غير صحيح.")

    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("المبلغ غير صحيح.")

    if not amount.is_finite() or amount <= 0:
        raise ValidationError("المبلغ يجب أن يكون أكبر من صفر.")

    if amount.as_tuple().exponent < -2:
        raise ValidationError("المبلغ يدعم منزلتين عشريتين كحد أقصى.")

    try:
        amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValidationError("المبلغ غير صحيح.")

    return amount


def _validate_non_negative_quantity(value, field_name="الكمية"):
    if isinstance(value, (bool, float)):
        raise ValidationError("الكمية غير صالحة.")

    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("الكمية غير صالحة.")

    if not quantity.is_finite() or quantity < 0:
        raise ValidationError("الكمية غير صالحة.")

    try:
        quantized = quantity.quantize(Decimal("0.001"))
    except InvalidOperation:
        raise ValidationError("الكمية غير صالحة.")

    if quantity != quantized:
        raise ValidationError("الكمية تدعم حتى 3 منازل عشرية.")

    return quantity


def _validate_approved_quantity(value):
    if isinstance(value, (bool, float)):
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø¹ØªÙ…Ø¯Ø© ØºÙŠØ± ØµØ§Ù„Ø­Ø©.")

    try:
        quantity = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø¹ØªÙ…Ø¯Ø© ØºÙŠØ± ØµØ§Ù„Ø­Ø©.")

    if not quantity.is_finite():
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø¹ØªÙ…Ø¯Ø© ØºÙŠØ± ØµØ§Ù„Ø­Ø©.")

    if quantity < 0:
        raise ValidationError("Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø¹ØªÙ…Ø¯Ø© Ù„Ø§ ÙŠÙ…ÙƒÙ† Ø£Ù† ØªÙƒÙˆÙ† Ø³Ø§Ù„Ø¨Ø©.")

    try:
        quantized = quantity.quantize(Decimal("0.001"))
    except InvalidOperation:
        raise ValidationError("الكمية غير صالحة.")

    if quantity != quantized:
        raise ValidationError(
            "Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø¹ØªÙ…Ø¯Ø© ØªØ¯Ø¹Ù… Ø­ØªÙ‰ 3 Ù…Ù†Ø§Ø²Ù„ Ø¹Ø´Ø±ÙŠØ©."
        )

    return quantity


def _normalize_return_item_id(value):
    if isinstance(value, bool):
        raise ValidationError("معرّف عنصر المرتجع غير صحيح.")

    if isinstance(value, int):
        if value <= 0:
            raise ValidationError("معرّف عنصر المرتجع غير صحيح.")

        return value

    if isinstance(value, str):
        candidate = value.strip()

        if (
            not candidate
            or not candidate.isascii()
            or not candidate.isdigit()
            or len(candidate) > 18
        ):
            raise ValidationError("معرّف عنصر المرتجع غير صحيح.")

        try:
            parsed = int(candidate)
        except (TypeError, ValueError):
            raise ValidationError("معرّف عنصر المرتجع غير صحيح.")

        if parsed <= 0:
            raise ValidationError("معرّف عنصر المرتجع غير صحيح.")

        return parsed

    raise ValidationError("معرّف عنصر المرتجع غير صحيح.")


def _generate_reference_number():
    today = timezone.now()

    while True:
        candidate = (
            f"RET-{today:%Y%m%d}-{uuid4().hex[:10].upper()}"
        )

        if not ReturnRequest.objects.filter(
            reference_number=candidate
        ).exists():
            return candidate


def _reserved_quantity_map(order_item_ids, exclude_request_id=None):
    """
    Reserved quantity per order item:
    PENDING -> requested_quantity, APPROVED -> approved_quantity,
    REJECTED -> 0.
    """

    queryset = ReturnItem.objects.filter(
        order_item_id__in=order_item_ids,
        return_request__owner_decision__in=[
            ReturnRequest.OwnerDecision.PENDING,
            ReturnRequest.OwnerDecision.APPROVED,
        ],
    )

    if exclude_request_id is not None:
        queryset = queryset.exclude(
            return_request_id=exclude_request_id
        )

    queryset = queryset.exclude(
        return_request__status=ReturnRequest.Status.CLOSED
    )

    rows = (
        queryset
        .values("order_item_id")
        .annotate(
            total=Sum(
                Case(
                    When(
                        return_request__owner_decision=(
                            ReturnRequest.OwnerDecision.PENDING
                        ),
                        then=F("requested_quantity"),
                    ),
                    When(
                        return_request__owner_decision=(
                            ReturnRequest.OwnerDecision.APPROVED
                        ),
                        then=Coalesce(
                            F("approved_quantity"),
                            Value(Decimal("0.000")),
                            output_field=DecimalField(
                                max_digits=12,
                                decimal_places=3,
                            ),
                        ),
                    ),
                    default=0,
                    output_field=DecimalField(
                        max_digits=12,
                        decimal_places=3,
                    ),
                )
            )
        )
    )

    return {row["order_item_id"]: row["total"] for row in rows}


@transaction.atomic
def create_return_request(
    *,
    customer,
    order_id,
    items,
    general_reason="",
    description="",
):
    """
    Create a return request for a DELIVERED order owned by the customer.

    Only DELIVERED orders are accepted. Quantities are reserved against the
    order items with select_for_update to prevent concurrent over-reservation.
    """

    if not is_customer(customer):
        raise PermissionDenied("Ø¥Ù†Ø´Ø§Ø¡ Ø§Ù„Ù…Ø±ØªØ¬Ø¹Ø§Øª Ù…ØªØ§Ø­ Ù„Ù„Ø¹Ù…Ù„Ø§Ø¡ ÙÙ‚Ø·.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=order_id, customer=customer)
        .first()
    )

    if order is None:
        raise ValidationError("Ø§Ù„Ø·Ù„Ø¨ ØºÙŠØ± Ù…ÙˆØ¬ÙˆØ¯.")

    if order.status != Order.Status.DELIVERED:
        raise ValidationError(
            "Ù„Ø§ ÙŠÙ…ÙƒÙ† Ø¥Ù†Ø´Ø§Ø¡ Ù…Ø±ØªØ¬Ø¹ Ø¥Ù„Ø§ Ù„Ù„Ø·Ù„Ø¨Ø§Øª Ø§Ù„ØªÙŠ ØªÙ… ØªØ³Ù„ÙŠÙ…Ù‡Ø§."
        )

    if not isinstance(items, (list, tuple)) or not items:
        raise ValidationError("ÙŠØ¬Ø¨ ØªØ­Ø¯ÙŠØ¯ Ø¹Ù†Ø§ØµØ± Ù„Ù„Ù…Ø±ØªØ¬Ø¹.")

    normalized = []
    seen = set()

    for entry in items:
        if not isinstance(entry, dict):
            raise ValidationError("Ø¨ÙŠØ§Ù†Ø§Øª Ø§Ù„Ø¹Ù†ØµØ± ØºÙŠØ± ØµØ­ÙŠØ­Ø©.")

        order_item_id = entry.get("order_item_id")
        quantity = _validate_positive_quantity(entry.get("quantity"))

        if order_item_id in seen:
            raise ValidationError(
                "Ù„Ø§ ÙŠÙ…ÙƒÙ† ØªÙƒØ±Ø§Ø± Ø¹Ù†ØµØ± Ø§Ù„Ø·Ù„Ø¨ ÙÙŠ Ù†ÙØ³ Ø·Ù„Ø¨ Ø§Ù„Ù…Ø±ØªØ¬Ø¹."
            )

        seen.add(order_item_id)
        normalized.append((order_item_id, quantity))

    order_item_ids = [item_id for item_id, _ in normalized]

    locked_items = {
        item.pk: item
        for item in OrderItem.objects
        .select_for_update()
        .filter(order=order, pk__in=order_item_ids)
    }

    for order_item_id, _ in normalized:
        if order_item_id not in locked_items:
            raise ValidationError(
                "Ø¹Ù†ØµØ± Ø§Ù„Ù…Ø±ØªØ¬Ø¹ Ù„Ø§ ÙŠÙ†ØªÙ…ÙŠ Ø¥Ù„Ù‰ Ù‡Ø°Ø§ Ø§Ù„Ø·Ù„Ø¨."
            )

    reserved = _reserved_quantity_map(order_item_ids)

    for order_item_id, quantity in normalized:
        order_item = locked_items[order_item_id]

        available = order_item.quantity - reserved.get(
            order_item_id,
            Decimal("0.000"),
        )

        if quantity > available:
            raise ValidationError(
                "Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…Ø·Ù„ÙˆØ¨Ø© ØªØªØ¬Ø§ÙˆØ² Ø§Ù„ÙƒÙ…ÙŠØ© Ø§Ù„Ù…ØªØ§Ø­Ø© Ù„Ù„Ø¥Ø±Ø¬Ø§Ø¹."
            )

    return_request = ReturnRequest.objects.create(
        reference_number=_generate_reference_number(),
        order=order,
        customer=customer,
        submitted_by=customer,
        general_reason=(general_reason or "").strip(),
        description=(description or "").strip(),
        status=ReturnRequest.Status.REQUESTED,
        owner_decision=ReturnRequest.OwnerDecision.PENDING,
    )

    ReturnItem.objects.bulk_create(
        [
            ReturnItem(
                return_request=return_request,
                order_item=locked_items[order_item_id],
                requested_quantity=quantity,
                approved_quantity=None,
                unit_value_snapshot=locked_items[order_item_id].unit_price,
            )
            for order_item_id, quantity in normalized
        ]
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=customer,
        action=AuditLog.Action.CREATE,
        entity="returns.ReturnRequest",
        entity_id=return_request.pk,
        summary=f"reference={return_request.reference_number}",
    )

    return return_request

@transaction.atomic
def review_return_request(
    *,
    reviewer,
    return_request_id,
    decision,
    items=None,
):
    """
    Approve or reject a pending return request.

    Approval requires an explicit approved quantity for every ReturnItem.
    The current request's pending reservation is excluded when rechecking
    availability against other active reservations.
    """

    if not (is_store_owner(reviewer) or is_store_staff(reviewer)):
        raise PermissionDenied("مراجعة المرتجعات متاحة للمالك أو الموظف.")

    if decision not in (
        ReturnRequest.OwnerDecision.APPROVED,
        ReturnRequest.OwnerDecision.REJECTED,
    ):
        raise ValidationError("قرار غير صحيح.")

    return_request = (
        ReturnRequest.objects
        .select_related("order")
        .filter(pk=return_request_id)
        .first()
    )

    if return_request is None:
        raise ValidationError("طلب المرتجع غير موجود.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=return_request.order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب الأصلي غير موجود.")

    list(OrderItem.objects.select_for_update().filter(order=order))

    return_request = (
        ReturnRequest.objects
        .select_for_update()
        .select_related("order")
        .get(pk=return_request_id)
    )

    if (
        return_request.owner_decision
        != ReturnRequest.OwnerDecision.PENDING
        or return_request.status
        not in (
            ReturnRequest.Status.REQUESTED,
            ReturnRequest.Status.UNDER_REVIEW,
        )
    ):
        raise ValidationError("تمت مراجعة هذا الطلب بالفعل.")

    return_items = list(
        ReturnItem.objects
        .select_for_update()
        .filter(return_request=return_request)
        .select_related("order_item")
    )

    for item in return_items:
        if item.order_item.order_id != return_request.order_id:
            raise ValidationError(
                "عنصر المرتجع لا ينتمي إلى نفس الطلب."
            )

    if decision == ReturnRequest.OwnerDecision.REJECTED:
        for item in return_items:
            item.approved_quantity = Decimal("0.000")
            item.save(update_fields=["approved_quantity"])

        return_request.owner_decision = (
            ReturnRequest.OwnerDecision.REJECTED
        )
        return_request.status = ReturnRequest.Status.REJECTED
        return_request.save(
            update_fields=["owner_decision", "status", "updated_at"]
        )

        from audit.models import AuditLog
        from audit.services import record_audit

        record_audit(
            actor=reviewer,
            action=AuditLog.Action.STATUS_CHANGE,
            entity="returns.ReturnRequest",
            entity_id=return_request.pk,
            summary=(
                f"reference={return_request.reference_number} "
                "decision=rejected"
            ),
        )

        return return_request

    if not isinstance(items, (list, tuple)) or not items:
        raise ValidationError("يجب تحديد الكميات المعتمدة لكل عنصر.")

    provided = {}
    for entry in items:
        if not isinstance(entry, dict):
            raise ValidationError("بيانات العنصر غير صحيحة.")

        return_item_id = _normalize_return_item_id(
            entry.get("return_item_id")
        )

        if return_item_id in provided:
            raise ValidationError("لا يمكن تكرار عنصر المرتجع.")

        provided[return_item_id] = _validate_approved_quantity(
            entry.get("approved_quantity")
        )

    return_item_ids = {item.pk for item in return_items}

    if set(provided) != return_item_ids:
        raise ValidationError(
            "يجب تحديد كمية معتمدة لكل عنصر مرتجع دون زيادة."
        )

    if all(value == 0 for value in provided.values()):
        raise ValidationError(
            "لا يمكن اعتماد طلب مرتجع بكميات صفرية للجميع."
        )

    order_item_ids = [item.order_item_id for item in return_items]

    other_reserved = _reserved_quantity_map(
        order_item_ids,
        exclude_request_id=return_request.pk,
    )

    for item in return_items:
        approved = provided[item.pk]

        if approved > item.requested_quantity:
            raise ValidationError(
                "الكمية المعتمدة تتجاوز الكمية المطلوبة."
            )

        available = item.order_item.quantity - other_reserved.get(
            item.order_item_id,
            Decimal("0.000"),
        )

        if approved > available:
            raise ValidationError(
                "الكمية المعتمدة تتجاوز الكمية المتاحة للإرجاع."
            )

        item.approved_quantity = approved
        item.save(update_fields=["approved_quantity"])

    return_request.owner_decision = ReturnRequest.OwnerDecision.APPROVED
    return_request.status = ReturnRequest.Status.APPROVED
    return_request.save(
        update_fields=["owner_decision", "status", "updated_at"]
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=reviewer,
        action=AuditLog.Action.STATUS_CHANGE,
        entity="returns.ReturnRequest",
        entity_id=return_request.pk,
        summary=(
            f"reference={return_request.reference_number} "
            "decision=approved"
        ),
    )

    return return_request

@transaction.atomic
def receive_return_items(
    *,
    receiver,
    return_request_id,
    items,
    note="",
):
    """
    Record a receipt of returned items against an approved return request.

    Partial receipts are allowed. Cumulative received quantity per ReturnItem
    must never exceed its approved_quantity. The request status is unchanged.
    """

    if not (is_store_owner(receiver) or is_store_staff(receiver)):
        raise PermissionDenied("استلام المرتجعات متاح للمالك أو الموظف.")

    return_request = (
        ReturnRequest.objects
        .select_related("order")
        .filter(pk=return_request_id)
        .first()
    )

    if return_request is None:
        raise ValidationError("طلب المرتجع غير موجود.")

    if (
        return_request.owner_decision
        != ReturnRequest.OwnerDecision.APPROVED
        or return_request.status != ReturnRequest.Status.APPROVED
    ):
        raise ValidationError("لا يمكن استلام مرتجع غير معتمد.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=return_request.order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب الأصلي غير موجود.")

    list(OrderItem.objects.select_for_update().filter(order=order))

    return_request = (
        ReturnRequest.objects
        .select_for_update()
        .select_related("order")
        .get(pk=return_request_id)
    )

    if (
        return_request.owner_decision
        != ReturnRequest.OwnerDecision.APPROVED
        or return_request.status != ReturnRequest.Status.APPROVED
    ):
        raise ValidationError("لا يمكن استلام مرتجع غير معتمد.")

    if not isinstance(items, (list, tuple)) or not items:
        raise ValidationError("يجب تحديد عناصر للاستلام.")

    normalized = []
    seen = set()

    for entry in items:
        if not isinstance(entry, dict):
            raise ValidationError("بيانات العنصر غير صحيحة.")

        return_item_id = _normalize_return_item_id(
            entry.get("return_item_id")
        )

        if return_item_id in seen:
            raise ValidationError("لا يمكن تكرار عنصر المرتجع.")

        seen.add(return_item_id)

        quantity = _validate_positive_quantity(
            entry.get("quantity")
        )

        normalized.append((return_item_id, quantity))

    return_items = {
        item.pk: item
        for item in ReturnItem.objects
        .select_for_update()
        .filter(return_request=return_request)
        .select_related("order_item")
    }

    for return_item_id, _ in normalized:
        if return_item_id not in return_items:
            raise ValidationError(
                "عنصر المرتجع لا ينتمي إلى هذا الطلب."
            )

    for return_item_id, _ in normalized:
        order_item = return_items[return_item_id].order_item

        if order_item.order_id != return_request.order_id:
            raise ValidationError(
                "عنصر المرتجع لا ينتمي إلى نفس الطلب."
            )

    received_rows = (
        ReturnReceiptItem.objects
        .filter(return_item_id__in=[rid for rid, _ in normalized])
        .values("return_item_id")
        .annotate(total=Sum("received_quantity"))
    )

    received = {
        row["return_item_id"]: row["total"] for row in received_rows
    }

    for return_item_id, quantity in normalized:
        return_item = return_items[return_item_id]

        if (
            return_item.approved_quantity is None
            or return_item.approved_quantity <= 0
        ):
            raise ValidationError(
                "لا يمكن استلام عنصر غير معتمد بكمية صفرية."
            )

        already = received.get(return_item_id, Decimal("0.000"))

        if already + quantity > return_item.approved_quantity:
            raise ValidationError(
                "الكمية المستلمة تتجاوز الكمية المعتمدة."
            )

    receipt = ReturnReceipt.objects.create(
        return_request=return_request,
        received_by=receiver,
        note=(note or "").strip(),
    )

    ReturnReceiptItem.objects.bulk_create(
        [
            ReturnReceiptItem(
                receipt=receipt,
                return_item=return_items[return_item_id],
                received_quantity=quantity,
            )
            for return_item_id, quantity in normalized
        ]
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=receiver,
        action=AuditLog.Action.CREATE,
        entity="returns.ReturnReceipt",
        entity_id=receipt.pk,
        summary=(
            f"reference={return_request.reference_number} "
            f"lines={len(normalized)}"
        ),
    )

    return receipt

@transaction.atomic
def recompute_order_return_status(*, order):
    """
    Recompute the order status from actually inspected quantities only.
    PARTIALLY_RETURNED when some quantity is inspected but not all items are
    complete; RETURNED when every order item is fully inspected.
    """

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=order.pk)
        .first()
    )

    if order is None:
        return order

    rows = (
        ReturnInspectionItem.objects
        .filter(receipt_item__return_item__order_item__order=order)
        .values("receipt_item__return_item__order_item_id")
        .annotate(total=Sum("inspected_quantity"))
    )

    inspected = {
        row["receipt_item__return_item__order_item_id"]: row["total"]
        for row in rows
    }

    order_items = list(order.items.all())

    if not order_items:
        return order

    any_inspected = False
    complete = True

    for order_item in order_items:
        quantity = inspected.get(order_item.pk, Decimal("0.000"))

        if quantity > 0:
            any_inspected = True

        if quantity < order_item.quantity:
            complete = False

    if complete:
        new_status = Order.Status.RETURNED
    elif any_inspected:
        new_status = Order.Status.PARTIALLY_RETURNED
    else:
        return order

    if order.status != new_status:
        order.status = new_status
        order.save(update_fields=["status", "updated_at"])

    return order


@transaction.atomic
def record_inspection(*, inspector, receipt_id, items, note=""):
    """
    Record an inspection against a receipt of an approved return request.

    Partial and repeated inspections are allowed. Cumulative inspected
    quantity per receipt item must not exceed received quantity. Order status
    is recomputed from actually inspected quantities in the same transaction.
    """

    if not (is_store_owner(inspector) or is_store_staff(inspector)):
        raise PermissionDenied("الفحص متاح للمالك أو الموظف.")

    receipt = (
        ReturnReceipt.objects
        .select_related("return_request__order")
        .filter(pk=receipt_id)
        .first()
    )

    if receipt is None:
        raise ValidationError("الاستلام غير موجود.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=receipt.return_request.order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب الأصلي غير موجود.")

    list(OrderItem.objects.select_for_update().filter(order=order))

    return_request = (
        ReturnRequest.objects
        .select_for_update()
        .select_related("order")
        .get(pk=receipt.return_request_id)
    )

    if (
        return_request.owner_decision
        != ReturnRequest.OwnerDecision.APPROVED
        or return_request.status != ReturnRequest.Status.APPROVED
    ):
        raise ValidationError("لا يمكن فحص مرتجع غير معتمد.")

    receipt = (
        ReturnReceipt.objects
        .select_for_update()
        .select_related("return_request")
        .get(pk=receipt_id)
    )

    if receipt.return_request_id != return_request.pk:
        raise ValidationError(
            "الاستلام لا يتبع طلب المرتجع المقفل."
        )

    if not isinstance(items, (list, tuple)) or not items:
        raise ValidationError("يجب تحديد عناصر للفحص.")

    normalized = []
    seen = set()

    for entry in items:
        if not isinstance(entry, dict):
            raise ValidationError("بيانات العنصر غير صحيحة.")

        receipt_item_id = _normalize_return_item_id(
            entry.get("receipt_item_id")
        )

        if receipt_item_id in seen:
            raise ValidationError("لا يمكن تكرار عنصر الاستلام.")

        seen.add(receipt_item_id)

        inspected = _validate_positive_quantity(
            entry.get("inspected_quantity")
        )

        damaged = _validate_non_negative_quantity(
            entry.get("damaged_quantity")
        )

        restock = _validate_non_negative_quantity(
            entry.get("restock_eligible_quantity")
        )

        if damaged > inspected:
            raise ValidationError(
                "الكمية التالفة تتجاوز الكمية المفحوصة."
            )

        if restock > inspected - damaged:
            raise ValidationError(
                "الكمية الصالحة تتجاوز الفحص بعد استبعاد التالف."
            )

        normalized.append(
            (receipt_item_id, inspected, damaged, restock)
        )

    receipt_items = {
        item.pk: item
        for item in ReturnReceiptItem.objects
        .select_for_update()
        .filter(receipt=receipt)
        .select_related("return_item")
    }

    for receipt_item_id, _, _, _ in normalized:
        if receipt_item_id not in receipt_items:
            raise ValidationError(
                "عنصر الاستلام لا ينتمي إلى هذا الاستلام."
            )

    inspected_rows = (
        ReturnInspectionItem.objects
        .filter(receipt_item_id__in=[rid for rid, _, _, _ in normalized])
        .values("receipt_item_id")
        .annotate(total=Sum("inspected_quantity"))
    )

    already = {
        row["receipt_item_id"]: row["total"] for row in inspected_rows
    }

    for receipt_item_id, inspected, _, _ in normalized:
        previous = already.get(receipt_item_id, Decimal("0.000"))

        if previous + inspected > receipt_items[receipt_item_id].received_quantity:
            raise ValidationError(
                "الكمية المفحوصة تتجاوز الكمية المستلمة."
            )

    inspection = ReturnInspection.objects.create(
        receipt=receipt,
        inspected_by=inspector,
        note=(note or "").strip(),
    )

    ReturnInspectionItem.objects.bulk_create(
        [
            ReturnInspectionItem(
                inspection=inspection,
                receipt_item=receipt_items[receipt_item_id],
                inspected_quantity=inspected,
                damaged_quantity=damaged,
                restock_eligible_quantity=restock,
            )
            for receipt_item_id, inspected, damaged, restock in normalized
        ]
    )

    previous_order_status = order.status
    updated_order = recompute_order_return_status(order=order)

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=inspector,
        action=AuditLog.Action.CREATE,
        entity="returns.ReturnInspection",
        entity_id=inspection.pk,
        summary=f"reference={return_request.reference_number}",
    )

    if (
        updated_order is not None
        and updated_order.status != previous_order_status
    ):
        record_audit(
            actor=inspector,
            action=AuditLog.Action.STATUS_CHANGE,
            entity="orders.Order",
            entity_id=updated_order.pk,
            summary=(
                f"order_number={updated_order.order_number} "
                f"from={previous_order_status} to={updated_order.status}"
            ),
        )

    return inspection

@transaction.atomic
def apply_restock(*, actor, inspection_item_ids):
    """
    Restock the remaining eligible quantity of the given inspection items.

    The whole operation is atomic. Existing ReturnRestockMovement quantities
    are subtracted so repeated calls never add the same quantity twice.
    """

    if not (is_store_owner(actor) or is_store_staff(actor)):
        raise PermissionDenied("إعادة التخزين متاحة للمالك أو الموظف.")

    if not isinstance(inspection_item_ids, (list, tuple)) or not inspection_item_ids:
        raise ValidationError("يجب تحديد عناصر فحص لإعادة التخزين.")

    normalized_ids = []
    seen = set()

    for raw_id in inspection_item_ids:
        item_id = _normalize_return_item_id(raw_id)

        if item_id in seen:
            raise ValidationError("لا يمكن تكرار عنصر الفحص.")

        seen.add(item_id)
        normalized_ids.append(item_id)

    unlocked_items = list(
        ReturnInspectionItem.objects
        .select_related(
            "receipt_item__return_item__order_item__order",
            "receipt_item__return_item__return_request",
        )
        .filter(pk__in=normalized_ids)
    )

    if len(unlocked_items) != len(normalized_ids):
        raise ValidationError("عنصر الفحص غير موجود.")

    order_ids = sorted({
        item.receipt_item.return_item.order_item.order_id
        for item in unlocked_items
    })

    request_ids = sorted({
        item.receipt_item.return_item.return_request_id
        for item in unlocked_items
    })

    receipt_ids = sorted({
        item.receipt_item.receipt_id
        for item in unlocked_items
    })

    receipt_item_ids = sorted({
        item.receipt_item_id
        for item in unlocked_items
    })

    inspection_ids = sorted({item.inspection_id for item in unlocked_items})

    for order_id in order_ids:
        list(Order.objects.select_for_update().filter(pk=order_id))

    list(
        OrderItem.objects
        .select_for_update()
        .filter(order_id__in=order_ids)
        .order_by("pk")
    )

    for request_id in request_ids:
        list(
            ReturnRequest.objects
            .select_for_update()
            .filter(pk=request_id)
        )

    for receipt_id in receipt_ids:
        list(
            ReturnReceipt.objects
            .select_for_update()
            .filter(pk=receipt_id)
        )

    list(
        ReturnReceiptItem.objects
        .select_for_update()
        .filter(pk__in=receipt_item_ids)
        .order_by("pk")
    )

    for inspection_id in inspection_ids:
        list(
            ReturnInspection.objects
            .select_for_update()
            .filter(pk=inspection_id)
        )

    locked_items = list(
        ReturnInspectionItem.objects
        .select_for_update()
        .select_related(
            "receipt_item__return_item__order_item",
            "receipt_item__return_item__return_request",
        )
        .filter(pk__in=normalized_ids)
        .order_by("pk")
    )

    for item in locked_items:
        return_request = item.receipt_item.return_item.return_request

        if (
            return_request.owner_decision
            != ReturnRequest.OwnerDecision.APPROVED
            or return_request.status != ReturnRequest.Status.APPROVED
        ):
            raise ValidationError("لا يمكن إعادة تخزين مرتجع غير معتمد.")

    for item in locked_items:
        if item.receipt_item.return_item.order_item.variant_id is None:
            raise ValidationError(
                "لا يمكن إعادة التخزين لعنصر محذوف الخيار."
            )

    existing_rows = (
        ReturnRestockMovement.objects
        .filter(inspection_item_id__in=normalized_ids)
        .values("inspection_item_id")
        .annotate(total=Sum("quantity"))
    )

    existing = {
        row["inspection_item_id"]: row["total"] for row in existing_rows
    }

    variant_ids = sorted({
        item.receipt_item.return_item.order_item.variant_id
        for item in locked_items
    })

    for variant_id in variant_ids:
        list(
            ProductVariant.objects
            .select_for_update()
            .filter(pk=variant_id)
        )

    restocked = []
    skipped = []

    for item in locked_items:
        already = existing.get(item.pk, Decimal("0.000"))

        if already > item.restock_eligible_quantity:
            raise ValidationError(
                "سجلات إعادة التخزين غير متسقة: "
                "المجموع يتجاوز الكمية المؤهلة."
            )

        remaining = item.restock_eligible_quantity - already

        if remaining <= 0:
            skipped.append(item.pk)
            continue

        order_item = item.receipt_item.return_item.order_item

        _, movement = change_stock(
            variant_id=order_item.variant_id,
            quantity=remaining,
            movement_type=StockMovement.MovementType.ADDITION,
            reason=f"إعادة تخزين مرتجع {item.pk}",
            user=actor,
            reference=f"return_restock:{item.pk}",
        )

        ReturnRestockMovement.objects.create(
            inspection_item=item,
            stock_movement=movement,
            quantity=remaining,
        )

        restocked.append({
            "inspection_item_id": item.pk,
            "quantity": remaining,
        })

    return {"restocked": restocked, "skipped": skipped}

@transaction.atomic
def settle_refund(*, actor, return_request_id, amount, note=""):
    """
    Settle a cash refund against an approved return request.

    Partial and full settlements are allowed. The approved amount minus the
    sum of SETTLED refunds is the remaining amount; a settlement can never
    exceed it. Completing the approved amount sets the request to REFUNDED.
    """

    if not (is_store_owner(actor) or is_store_staff(actor)):
        raise PermissionDenied("تسوية المبالغ متاحة للمالك أو الموظف.")

    amount = _validate_money_amount(amount)

    return_request = (
        ReturnRequest.objects
        .select_related("order")
        .filter(pk=return_request_id)
        .first()
    )

    if return_request is None:
        raise ValidationError("طلب المرتجع غير موجود.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=return_request.order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب الأصلي غير موجود.")

    list(OrderItem.objects.select_for_update().filter(order=order))

    return_request = (
        ReturnRequest.objects
        .select_for_update()
        .select_related("order")
        .get(pk=return_request_id)
    )

    if (
        return_request.owner_decision
        != ReturnRequest.OwnerDecision.APPROVED
        or return_request.status != ReturnRequest.Status.APPROVED
    ):
        raise ValidationError("لا يمكن تسوية مرتجع غير معتمد.")

    if (
        return_request.approved_amount is None
        or return_request.approved_amount <= 0
    ):
        raise ValidationError("لا يوجد مبلغ معتمد للتسوية.")

    settled_total = (
        Refund.objects
        .filter(
            return_request=return_request,
            status=Refund.Status.SETTLED,
        )
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    remaining = return_request.approved_amount - settled_total

    if amount > remaining:
        raise ValidationError("المبلغ يتجاوز المتبقي من المبلغ المعتمد.")

    refund = Refund.objects.create(
        return_request=return_request,
        amount=amount,
        method=Refund.Method.CASH,
        status=Refund.Status.SETTLED,
        performed_by=actor,
        note=(note or "").strip(),
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=actor,
        action=AuditLog.Action.REFUND,
        entity="returns.Refund",
        entity_id=refund.pk,
        summary=f"reference={return_request.reference_number}",
    )

    if settled_total + amount == return_request.approved_amount:
        previous_status = return_request.status
        return_request.status = ReturnRequest.Status.REFUNDED
        return_request.save(
            update_fields=["status", "updated_at"]
        )

        record_audit(
            actor=actor,
            action=AuditLog.Action.STATUS_CHANGE,
            entity="returns.ReturnRequest",
            entity_id=return_request.pk,
            summary=(
                f"reference={return_request.reference_number} "
                f"from={previous_status} to={return_request.status}"
            ),
        )

    return refund

@transaction.atomic
def close_return_request(*, actor, return_request_id):
    """
    Close a return request.

    REJECTED requests close directly. REFUNDED/SETTLED requests require all
    approved quantities received, all received quantities inspected, and (when
    a positive approved_amount exists) full refund settlement. CLOSED is
    idempotent. Order status, Refund records and stock are never modified.
    """

    if not (is_store_owner(actor) or is_store_staff(actor)):
        raise PermissionDenied("إغلاق المرتجعات متاحة للمالك أو الموظف.")

    return_request = (
        ReturnRequest.objects
        .select_related("order")
        .filter(pk=return_request_id)
        .first()
    )

    if return_request is None:
        raise ValidationError("طلب المرتجع غير موجود.")

    order = (
        Order.objects
        .select_for_update()
        .filter(pk=return_request.order_id)
        .first()
    )

    if order is None:
        raise ValidationError("الطلب الأصلي غير موجود.")

    list(OrderItem.objects.select_for_update().filter(order=order))

    return_request = (
        ReturnRequest.objects
        .select_for_update()
        .select_related("order")
        .get(pk=return_request_id)
    )

    list(
        ReturnReceipt.objects
        .select_for_update()
        .filter(return_request=return_request)
    )

    list(
        ReturnReceiptItem.objects
        .select_for_update()
        .filter(receipt__return_request=return_request)
    )

    list(
        ReturnInspection.objects
        .select_for_update()
        .filter(receipt__return_request=return_request)
    )

    list(
        ReturnInspectionItem.objects
        .select_for_update()
        .filter(inspection__receipt__return_request=return_request)
    )

    if return_request.status == ReturnRequest.Status.CLOSED:
        return return_request

    if return_request.status == ReturnRequest.Status.REJECTED:
        previous_status = return_request.status
        return_request.status = ReturnRequest.Status.CLOSED
        return_request.save(
            update_fields=["status", "updated_at"]
        )

        from audit.models import AuditLog
        from audit.services import record_audit

        record_audit(
            actor=actor,
            action=AuditLog.Action.STATUS_CHANGE,
            entity="returns.ReturnRequest",
            entity_id=return_request.pk,
            summary=(
                f"reference={return_request.reference_number} "
                f"from={previous_status} to={return_request.status}"
            ),
        )

        return return_request

    if return_request.status not in (
        ReturnRequest.Status.REFUNDED,
        ReturnRequest.Status.SETTLED,
    ):
        raise ValidationError(
            "لا يمكن إغلاق الطلب من حالته الحالية."
        )

    items = list(return_request.items.select_related("order_item"))

    received_rows = (
        ReturnReceiptItem.objects
        .filter(return_item__return_request=return_request)
        .values("return_item_id")
        .annotate(total=Sum("received_quantity"))
    )

    received = {
        row["return_item_id"]: row["total"] for row in received_rows
    }

    inspected_rows = (
        ReturnInspectionItem.objects
        .filter(
            inspection__receipt__return_request=return_request
        )
        .values("receipt_item__return_item_id")
        .annotate(total=Sum("inspected_quantity"))
    )

    inspected = {
        row["receipt_item__return_item_id"]: row["total"]
        for row in inspected_rows
    }

    for item in items:
        if item.approved_quantity is None:
            raise ValidationError(
                "الكمية المعتمدة مفقودة أو غير متسقة."
            )

        approved = item.approved_quantity
        received_quantity = received.get(item.pk, Decimal("0.000"))
        inspected_quantity = inspected.get(item.pk, Decimal("0.000"))

        if received_quantity < approved:
            raise ValidationError(
                "لم يتم استلام كل الكميات المعتمدة."
            )

        if inspected_quantity < received_quantity:
            raise ValidationError(
                "توجد كميات مستلمة غير مفحوصة."
            )

    if (
        return_request.approved_amount is not None
        and return_request.approved_amount > 0
    ):
        settled_total = (
            Refund.objects
            .filter(
                return_request=return_request,
                status=Refund.Status.SETTLED,
            )
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )

        if settled_total != return_request.approved_amount:
            raise ValidationError(
                "لم يتم استكمال تسوية المبلغ المعتمد."
            )

    previous_status = return_request.status
    return_request.status = ReturnRequest.Status.CLOSED
    return_request.save(
        update_fields=["status", "updated_at"]
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=actor,
        action=AuditLog.Action.STATUS_CHANGE,
        entity="returns.ReturnRequest",
        entity_id=return_request.pk,
        summary=(
            f"reference={return_request.reference_number} "
            f"from={previous_status} to={return_request.status}"
        ),
    )

    return return_request
