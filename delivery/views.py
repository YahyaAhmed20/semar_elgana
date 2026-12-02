from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_store_owner, is_store_staff

from .selectors import get_delivery_zones, get_delivery_zone_by_id
from .services import (
    create_delivery_zone,
    update_delivery_zone,
    activate_delivery_zone,
    deactivate_delivery_zone,
)


def _get_zone_or_404(zone_id):
    zone = get_delivery_zone_by_id(zone_id=zone_id)
    if zone is None:
        raise Http404("منطقة التوصيل غير موجودة.")
    return zone


@login_required
def delivery_zone_list(request):
    if not (
        is_store_owner(request.user)
        or is_store_staff(request.user)
    ):
        raise PermissionDenied(
            "ليس لديك صلاحية عرض مناطق التوصيل."
        )

    zones = get_delivery_zones()

    return render(
        request,
        "delivery/zone_list.html",
        {
            "zones": zones,
            "can_manage": is_store_owner(request.user),
        },
    )


@login_required
def delivery_zone_create(request):
    if not is_store_owner(request.user):
        raise PermissionDenied(
            "إضافة مناطق التوصيل متاحة لمالك المتجر فقط."
        )

    if request.method == "POST":
        try:
            create_delivery_zone(
                user=request.user,
                name=request.POST.get("name", ""),
                delivery_fee=request.POST.get("delivery_fee", ""),
                minimum_order=request.POST.get("minimum_order") or None,
                estimated_delivery_minutes=(
                    request.POST.get("estimated_delivery_minutes") or None
                ),
            )

        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))

        else:
            messages.success(
                request,
                "تمت إضافة منطقة التوصيل بنجاح.",
            )
            return redirect("delivery:list")

    return render(
        request,
        "delivery/zone_form.html",
        {
            "zone": None,
            "page_title": "إضافة منطقة توصيل",
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def delivery_zone_update(request, zone_id):
    if not is_store_owner(request.user):
        raise PermissionDenied(
            "تعديل مناطق التوصيل متاح لمالك المتجر فقط."
        )

    zone = _get_zone_or_404(zone_id)

    if request.method == "POST":
        try:
            update_delivery_zone(
                user=request.user,
                zone_id=zone.pk,
                name=request.POST.get("name", ""),
                delivery_fee=request.POST.get("delivery_fee", ""),
                minimum_order=request.POST.get("minimum_order") or None,
                estimated_delivery_minutes=(
                    request.POST.get("estimated_delivery_minutes") or None
                ),
            )

        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))

        else:
            messages.success(
                request,
                "تم تحديث منطقة التوصيل بنجاح.",
            )
            return redirect("delivery:list")

    return render(
        request,
        "delivery/zone_form.html",
        {
            "zone": zone,
            "page_title": "تعديل منطقة توصيل",
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
@require_POST
def delivery_zone_activate(request, zone_id):
    if not is_store_owner(request.user):
        raise PermissionDenied(
            "تغيير حالة منطقة التوصيل متاح لمالك المتجر فقط."
        )

    zone = _get_zone_or_404(zone_id)

    try:
        activate_delivery_zone(
            user=request.user,
            zone_id=zone.pk,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "تم تفعيل منطقة التوصيل.")

    return redirect("delivery:list")


@login_required
@require_POST
def delivery_zone_deactivate(request, zone_id):
    if not is_store_owner(request.user):
        raise PermissionDenied(
            "تغيير حالة منطقة التوصيل متاح لمالك المتجر فقط."
        )

    zone = _get_zone_or_404(zone_id)

    try:
        deactivate_delivery_zone(
            user=request.user,
            zone_id=zone.pk,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "تم تعطيل منطقة التوصيل.")

    return redirect("delivery:list")