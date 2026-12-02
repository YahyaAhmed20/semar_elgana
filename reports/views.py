from datetime import date

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render
from django.utils import timezone

from accounts.permissions import is_store_owner, is_store_staff

from commissions.selectors import commission_summary

from .services import build_financial_report


def _can_view_reports(user):
    return is_store_owner(user) or is_store_staff(user)


def _parse_period(request):
    today = timezone.localdate()
    default_start = today.replace(day=1)

    raw_start = request.GET.get("start")
    raw_end = request.GET.get("end")

    try:
        start = date.fromisoformat(raw_start) if raw_start else default_start
        end = date.fromisoformat(raw_end) if raw_end else None
    except (TypeError, ValueError):
        raise ValidationError("الفترة الزمنية غير صالحة.")

    if end is None:
        end = date(start.year + (start.month // 12), start.month % 12 + 1, 1)

    if end <= start:
        raise ValidationError("نهاية الفترة يجب أن تكون بعد بدايتها.")

    return start, end


@login_required
def reports_dashboard(request):
    if not _can_view_reports(request.user):
        raise PermissionDenied("الوصول إلى التقارير متاح للمالك والموظفين فقط.")

    try:
        start, end = _parse_period(request)
    except ValidationError as error:
        return render(
            request,
            "reports/dashboard.html",
            {"error": error.messages[0]},
        )

    context = build_financial_report(start=start, end=end)
    context["start"] = start
    context["end"] = end
    context["commission"] = commission_summary(start=start, end=end)

    return render(request, "reports/dashboard.html", context)