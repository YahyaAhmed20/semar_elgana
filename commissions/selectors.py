from decimal import Decimal

from django.db.models import Sum

from store_settings.models import StoreSettings

from .models import CommissionPayout, OrderCommission, StoreCommissionRate


def get_store_rate(store):
    return StoreCommissionRate.objects.filter(store=store).first()


def get_all_store_rates():
    return (
        StoreCommissionRate.objects
        .select_related("store", "updated_by")
        .order_by("store__store_name")
    )


def get_order_commission(order):
    return OrderCommission.objects.filter(order=order).first()


def get_commissions_for_period(*, start, end, store=None):
    # Order has no store FK (single-store); ``store`` is accepted for API
    # symmetry but does not filter here.
    qs = OrderCommission.objects.filter(
        created_at__date__gte=start,
        created_at__date__lt=end,
    )

    return qs.select_related("order").order_by("-created_at")


def get_payouts_for_period(*, start, end, store=None):
    # A payout is allocated to the period it pays for (period_start), not the
    # date it was recorded (created_at).
    qs = CommissionPayout.objects.filter(
        period_start__gte=start,
        period_start__lt=end,
    )

    if store is not None:
        qs = qs.filter(store=store)

    return qs.select_related("store", "developer").order_by(
        "period_start", "-created_at"
    )


def commission_summary(*, start, end, store=None):
    """
    Due / paid / remaining for [start, end).

    Due is the sum of commissions accrued (orders delivered) in the period.
    Paid is the sum of payouts ALLOCATED to the period (by period_start), even
    when recorded in a later month. Remaining = due − paid. Payouts are a
    separate ledger and never mark a commission paid automatically.
    """

    commissions = OrderCommission.objects.filter(
        created_at__date__gte=start,
        created_at__date__lt=end,
    )
    payouts = CommissionPayout.objects.filter(
        period_start__gte=start,
        period_start__lt=end,
    )

    if store is not None:
        # Order has no store FK (single-store); payouts are store-scoped.
        payouts = payouts.filter(store=store)

    due = commissions.aggregate(total=Sum("commission_amount"))["total"] or Decimal("0.00")
    paid = payouts.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    return {
        "due": due,
        "paid": paid,
        "remaining": due - paid,
    }


def get_store_summaries(*, start, end):
    """
    Per-store due / paid / remaining for the developer monthly report.

    Single-store today, but keyed by store so it stays correct if more stores
    are added later.
    """

    summaries = []

    stores = StoreSettings.objects.all().order_by("store_name")

    for store in stores:
        summary = commission_summary(start=start, end=end, store=store)
        due = summary["due"]
        paid = summary["paid"]

        if due == 0 and paid == 0:
            continue

        summaries.append(
            {
                "store": store,
                "due": due,
                "paid": paid,
                "remaining": summary["remaining"],
            }
        )

    return summaries