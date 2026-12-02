from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.permissions import is_store_owner

from .selectors import get_active_store_settings
from .services import get_store_settings, update_store_settings

EDITABLE_TEXT_FIELDS = (
    "store_name",
    "phone",
    "email",
    "address",
    "working_hours",
    "policies",
    "primary_color",
    "secondary_color",
)


def _require_store_owner(user):
    if not is_store_owner(user):
        raise PermissionDenied(
            "تعديل إعدادات المتجر متاح للمالك فقط."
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


def public_store_settings(request):
    settings = get_active_store_settings()

    public_settings = None
    if settings is not None:
        public_settings = {
            "store_name": settings.store_name,
            "logo": settings.logo,
            "phone": settings.phone,
            "email": settings.email,
            "address": settings.address,
            "working_hours": settings.working_hours,
            "policies": settings.policies,
            "primary_color": settings.primary_color,
            "secondary_color": settings.secondary_color,
        }

    return render(
        request,
        "store_settings/public.html",
        {"settings": public_settings},
    )


@login_required
@require_http_methods(["GET", "POST"])
def store_settings_edit(request):
    _require_store_owner(request.user)

    if request.method == "POST":
        fields = {
            name: request.POST.get(name, "")
            for name in EDITABLE_TEXT_FIELDS
            if name in request.POST
        }

        if "accepts_orders" in request.POST:
            fields["accepts_orders"] = True
        elif request.POST.get("settings_form") == "1":
            fields["accepts_orders"] = False

        logo = request.FILES.get("logo")
        if logo:
            fields["logo"] = logo

        try:
            update_store_settings(
                actor=request.user,
                **fields,
            )

        except (ValidationError, PermissionDenied) as error:
            _show_errors(request, error)
            return redirect("store_settings:edit")

        messages.success(request, "تم تحديث إعدادات المتجر بنجاح.")
        return redirect("store_settings:edit")

    return render(
        request,
        "store_settings/edit.html",
        {"settings": get_store_settings()},
    )