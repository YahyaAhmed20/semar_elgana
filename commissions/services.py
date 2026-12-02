from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum

from accounts.permissions import is_platform_developer
from store_settings.models import StoreSettings
from store_settings.services import get_store_settings

from .models import CommissionPayout, OrderCommission, StoreCommissionRate

DEFAULT_RATE_PERCENT = Decimal("5.00")
_CENTS = Decimal("0.01")


def _validate_period(period_start, period_end):
    """
    Enforce the report month convention [first of month, first of next month).

    A payout period must match exactly one report month so the period shown in
    the developer dashboard is the same period used to compute the remaining
    due.
    """

    if not isinstance(period_start, date) or not isinstance(period_end, date):
        raise ValidationError({"period": "الفترة غير صالحة."})

    if period_start.day != 1:
        raise ValidationError(
            {"period_start": "يجب أن تبدأ الفترة في أول الشهر."}
        )

    if period_start.month == 12:
        expected_end = date(period_start.year + 1, 1, 1)
    else:
        expected_end = date(period_start.year, period_start.month + 1, 1)

    if period_end != expected_end:
        raise ValidationError(
            {"period_end": "يجب أن تكون نهاية الفترة أول الشهر التالي."}
        )


def _validate_rate(rate_percent):
    try:
        rate = Decimal(str(rate_percent))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"rate_percent": "النسبة غير صالحة."})

    if rate < Decimal("0") or rate > Decimal("100"):
        raise ValidationError(
            {"rate_percent": "النسبة يجب أن تكون بين 0 و 100."}
        )

    return rate.quantize(_CENTS, rounding=ROUND_HALF_UP)


def get_effective_rate(store):
    """Return the store's rate, or the 5% default when unset."""

    row = StoreCommissionRate.objects.filter(store=store).first()

    if row is not None:
        return row.rate_percent

    return DEFAULT_RATE_PERCENT


@transaction.atomic
def set_store_rate(*, actor, store, rate_percent):
    """Set the commission rate for a store. Platform developer only."""

    if not is_platform_developer(actor):
        raise PermissionDenied(
            "تعديل نسبة العمولة متاح لمطور المنصة فقط."
        )

    if not isinstance(store, StoreSettings):
        raise ValidationError("المتجر غير صالح.")

    rate = _validate_rate(rate_percent)

    row, _ = StoreCommissionRate.objects.get_or_create(
        store=store,
        defaults={"rate_percent": rate, "updated_by": actor},
    )

    if row.rate_percent != rate or row.updated_by_id != actor.pk:
        row.rate_percent = rate
        row.updated_by = actor
        row.save(update_fields=["rate_percent", "updated_by", "updated_at"])

    return row


def accrue_for_order(*, order):
    """
    Accrue the developer commission for a delivered order.

    Called inside the order status transition transaction. Idempotent: the
    OneToOne order relation plus get_or_create ensure a single row even if the
    delivery callback fires repeatedly. The rate and amount are snapshotted.
    """

    store = get_store_settings()
    rate = get_effective_rate(store)

    amount = (order.subtotal * rate / Decimal("100")).quantize(
        _CENTS,
        rounding=ROUND_HALF_UP,
    )

    commission, _ = OrderCommission.objects.get_or_create(
        order=order,
        defaults={
            "rate_percent": rate,
            "commission_amount": amount,
        },
    )

    return commission


@transaction.atomic
def record_payout(
    *,
    actor,
    developer,
    store,
    amount,
    period_start,
    period_end,
    note="",
):
    """
    Record a payout from the store owner to the developer.

    Platform developer only (dashboard). Never triggers an electronic transfer.
    """

    if not is_platform_developer(actor):
        raise PermissionDenied(
            "تسجيل دفعات العمولة متاح لمطور المنصة فقط."
        )

    if not isinstance(store, StoreSettings):
        raise ValidationError("المتجر غير صالح.")

    # Lock the store row so two concurrent payouts cannot both pass the
    # remaining-due check and overpay the same period. This row-level lock is
    # enforced on PostgreSQL; on SQLite (the test database) select_for_update
    # is a no-op, so true concurrent overpay is NOT verified there.
    store = StoreSettings.objects.select_for_update().get(pk=store.pk)

    if getattr(developer, "role", None) != "platform_developer":
        raise ValidationError("المطور غير صالح.")

    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"amount": "المبلغ غير صالح."})

    if value <= Decimal("0"):
        raise ValidationError({"amount": "المبلغ يجب أن يكون أكبر من صفر."})

    _validate_period(period_start, period_end)

    if not isinstance(note, str):
        raise ValidationError({"note": "الملاحظة غير صالحة."})

    value = value.quantize(_CENTS, rounding=ROUND_HALF_UP)

    # Prevent paying more than the remaining due for the specified period.
    due = (
        OrderCommission.objects
        .filter(
            created_at__date__gte=period_start,
            created_at__date__lt=period_end,
        )
        .aggregate(total=Sum("commission_amount"))["total"]
        or Decimal("0.00")
    )
    already_paid = (
        CommissionPayout.objects
        .filter(
            store=store,
            period_start__gte=period_start,
            period_start__lt=period_end,
        )
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    if value > (due - already_paid):
        raise ValidationError(
            {"amount": "المبلغ يتجاوز المتبقي المستحق للفترة المحددة."}
        )

    return CommissionPayout.objects.create(
        developer=developer,
        store=store,
        amount=value,
        period_start=period_start,
        period_end=period_end,
        note=note.strip(),
        created_by=actor,
    )