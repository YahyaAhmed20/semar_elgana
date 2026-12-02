
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.models import UserRole

from .selectors import (
    get_customer_addresses,
    get_customer_address_by_id,
)
from .services import (
    create_address,
    update_address,
    set_default_address,
    deactivate_address,
)


def _require_customer(request):
    if request.user.role != UserRole.CUSTOMER:
        raise PermissionDenied(
            "This page is available to customers only."
        )


def _get_address_or_404(*, customer, address_id):
    address = get_customer_address_by_id(
        customer=customer,
        address_id=address_id,
    )

    if address is None:
        raise Http404("Address not found.")

    return address


def _show_validation_errors(request, error):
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

def _address_form_context(*, address=None, form_data=None):
    return {
        "address": address,
        "form_data": form_data,
    }


@login_required
def address_list(request):
    _require_customer(request)

    addresses = get_customer_addresses(
        customer=request.user,
    )

    return render(
        request,
        "customers/address_list.html",
        {"addresses": addresses},
    )


@login_required
def address_create(request):
    _require_customer(request)

    if request.method == "POST":
        try:
            create_address(
                user=request.user,
                recipient_name=request.POST.get("recipient_name", ""),
                phone=request.POST.get("phone", ""),
                address_details=request.POST.get("address_details", ""),
                landmark=request.POST.get("landmark", ""),
                is_default="is_default" in request.POST,
            )

            messages.success(request, "Address added successfully.")
            return redirect("customers:list")

        except ValidationError as error:
            _show_validation_errors(request, error)

    return render(
        request,
        "customers/address_form.html",
        _address_form_context(form_data=request.POST if request.method == "POST" else None),
    )


@login_required
def address_update(request, address_id):
    _require_customer(request)

    address = _get_address_or_404(
        customer=request.user,
        address_id=address_id,
    )

    if request.method == "POST":
        try:
            update_address(
                user=request.user,
                address_id=address.id,
                recipient_name=request.POST.get("recipient_name", ""),
                phone=request.POST.get("phone", ""),
                address_details=request.POST.get("address_details", ""),
                landmark=request.POST.get("landmark", ""),
                is_default="is_default" in request.POST,
            )

            messages.success(request, "Address updated successfully.")
            return redirect("customers:list")

        except ValidationError as error:
            _show_validation_errors(request, error)

    return render(
        request,
        "customers/address_form.html",
        _address_form_context(
            address=address,
            form_data=request.POST if request.method == "POST" else None,
        ),
    )


@login_required
@require_POST
def address_set_default(request, address_id):
    _require_customer(request)

    _get_address_or_404(
        customer=request.user,
        address_id=address_id,
    )

    try:
        set_default_address(
            user=request.user,
            address_id=address_id,
        )
        messages.success(request, "Default address updated.")

    except (ValidationError, PermissionDenied) as error:
        _show_validation_errors(request, error)

    return redirect("customers:list")


@login_required
@require_POST
def address_deactivate(request, address_id):
    _require_customer(request)

    _get_address_or_404(
        customer=request.user,
        address_id=address_id,
    )

    try:
        deactivate_address(
            user=request.user,
            address_id=address_id,
        )
        messages.success(request, "Address deactivated.")

    except (ValidationError, PermissionDenied) as error:
        _show_validation_errors(request, error)

    return redirect("customers:list")
