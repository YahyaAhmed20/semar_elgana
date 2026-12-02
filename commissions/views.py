from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.models import UserRole
from accounts.permissions import is_platform_developer
from store_settings.services import get_store_settings

from .selectors import (
    commission_summary,
    get_all_store_rates,
    get_commissions_for_period,
    get_payouts_for_period,
    get_store_summaries,
)
from .services import record_payout, set_store_rate


def _require_platform_developer(user):
    if not is_platform_developer(user):
        raise PermissionDenied(
            "لوحة المطور متاحة لمطور المنصة فقط."
        )


def _show_errors(request, error):
    if isinstance(error, PermissionDenied):
        messages.error(request, str(error))
        return

    if hasattr(error, "message_dict"):
        for field_errors in error.message_dict.values():
            for message in field_errors:
                messages.error(request, message)
        return

    for message in error.messages:
        messages.error(request, message)


def _default_period():
    today = timezone.localdate()
    start = today.replace(day=1)
    end = date(start.year + (start.month // 12), start.month % 12 + 1, 1)
    return start, end


@login_required
@require_http_methods(["GET", "POST"])
def developer_dashboard(request):
    _require_platform_developer(request.user)

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "rate":
            try:
                rate = request.POST.get("rate_percent", "")
                set_store_rate(
                    actor=request.user,
                    store=get_store_settings(),
                    rate_percent=rate,
                )
            except (ValidationError, PermissionDenied) as error:
                _show_errors(request, error)
                return redirect("commissions:dashboard")

            messages.success(request, "تم تحديث نسبة العمولة.")
            return redirect("commissions:dashboard")

        if action == "payout":
            try:
                from accounts.models import User

                developer = User.objects.filter(
                    pk=request.POST.get("developer", "")
                ).first()
                record_payout(
                    actor=request.user,
                    developer=developer,
                    store=get_store_settings(),
                    amount=request.POST.get("amount", ""),
                    period_start=_parse_date(
                        request.POST.get("period_start", "")
                    ),
                    period_end=_parse_date(
                        request.POST.get("period_end", "")
                    ),
                    note=request.POST.get("note", ""),
                )
            except (ValidationError, PermissionDenied) as error:
                _show_errors(request, error)
                return redirect("commissions:dashboard")

            messages.success(request, "تم تسجيل الدفعة.")
            return redirect("commissions:dashboard")

        messages.error(request, "إجراء غير معروف.")
        return redirect("commissions:dashboard")

    start, end = _default_period()

    from accounts.models import User

    context = {
        "start": start,
        "end": end,
        "summary": commission_summary(start=start, end=end),
        "store_summaries": get_store_summaries(start=start, end=end),
        "rates": get_all_store_rates(),
        "commissions": get_commissions_for_period(start=start, end=end),
        "payouts": get_payouts_for_period(start=start, end=end),
        "developers": User.objects.filter(role=UserRole.PLATFORM_DEVELOPER),
        "store": get_store_settings(),
    }

    return render(
        request,
        "commissions/dashboard.html",
        context,
    )


def _parse_date(raw):
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValidationError({"period": "التاريخ غير صالح."})