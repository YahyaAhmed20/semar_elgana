from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_http_methods

from accounts.models import UserRole
from accounts.permissions import is_store_owner, is_store_staff

from .selectors import (
    get_all_return_requests,
    get_customer_return_request_by_id,
    get_customer_return_requests,
    get_return_request_by_id,
)
from .services import (
    apply_restock,
    close_return_request,
    create_return_request,
    receive_return_items,
    record_inspection,
    review_return_request,
    settle_refund,
)


def _require_customer(user):
    if user.role != UserRole.CUSTOMER:
        raise PermissionDenied(
            "This page is available to customers only."
        )


def _require_return_access(user):
    if not (is_store_owner(user) or is_store_staff(user)):
        raise PermissionDenied(
            "You do not have permission to manage returns."
        )


def _get_customer_return_or_404(*, customer, return_request_id):
    return_request = get_customer_return_request_by_id(
        customer=customer,
        return_request_id=return_request_id,
    )

    if return_request is None:
        raise Http404("Return request not found.")

    return return_request


def _get_return_or_404(*, return_request_id):
    return_request = get_return_request_by_id(
        return_request_id=return_request_id,
    )

    if return_request is None:
        raise Http404("Return request not found.")

    return return_request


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


def _zip_post_lists(request, fields):
    """
    Build a list of dicts from repeated POST fields.

    Returns None when any field is missing or the field lengths differ.
    """

    lists = [request.POST.getlist(name) for name in fields]

    if not all(lists):
        return None

    if len({len(values) for values in lists}) != 1:
        return None

    return [
        dict(zip(fields, values))
        for values in zip(*lists)
    ]


@login_required
def return_list(request):
    _require_customer(request.user)

    return_requests = get_customer_return_requests(
        customer=request.user,
    )

    return render(
        request,
        "returns/return_list.html",
        {"return_requests": return_requests},
    )


@login_required
@require_http_methods(["GET", "POST"])
def return_create(request):
    _require_customer(request.user)

    if request.method == "POST":
        order_id = request.POST.get("order_id", "").strip()
        items = _zip_post_lists(
            request,
            ["order_item_id", "quantity"],
        )

        if not order_id.isdigit() or items is None:
            messages.error(request, "بيانات المرتجع غير صحيحة.")
            return redirect("returns:list")

        normalized_items = []
        try:
            for entry in items:
                normalized_items.append({
                    "order_item_id": int(entry["order_item_id"]),
                    "quantity": entry["quantity"],
                })
        except (KeyError, TypeError, ValueError):
            messages.error(request, "بيانات المرتجع غير صحيحة.")
            return redirect("returns:list")

        try:
            return_request = create_return_request(
                customer=request.user,
                order_id=int(order_id),
                items=normalized_items,
                general_reason=request.POST.get("general_reason", ""),
                description=request.POST.get("description", ""),
            )

        except (ValidationError, PermissionDenied) as error:
            _show_errors(request, error)
            return redirect("returns:list")

        messages.success(request, "تم إنشاء طلب المرتجع بنجاح.")
        return redirect(
            "returns:detail",
            return_request_id=return_request.pk,
        )

    return render(
        request,
        "returns/return_form.html",
        {},
    )


@login_required
def return_detail(request, return_request_id):
    _require_customer(request.user)

    return_request = _get_customer_return_or_404(
        customer=request.user,
        return_request_id=return_request_id,
    )

    return render(
        request,
        "returns/return_detail.html",
        {"return_request": return_request},
    )


@login_required
def manage_return_list(request):
    _require_return_access(request.user)

    return_requests = get_all_return_requests()

    return render(
        request,
        "returns/manage_return_list.html",
        {"return_requests": return_requests},
    )


@login_required
def manage_return_detail(request, return_request_id):
    _require_return_access(request.user)

    return_request = _get_return_or_404(
        return_request_id=return_request_id,
    )

    return render(
        request,
        "returns/manage_return_detail.html",
        {"return_request": return_request},
    )


@login_required
@require_POST
def return_review(request, return_request_id):
    _require_return_access(request.user)

    _get_return_or_404(return_request_id=return_request_id)

    decision = request.POST.get("decision", "")
    items = _zip_post_lists(
        request,
        ["return_item_id", "approved_quantity"],
    )

    if decision != "rejected" and items is None:
        messages.error(request, "بيانات المراجعة غير صحيحة.")
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    try:
        review_return_request(
            reviewer=request.user,
            return_request_id=return_request_id,
            decision=decision,
            items=items,
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    messages.success(request, "تمت مراجعة طلب المرتجع.")
    return redirect(
        "returns:manage_detail",
        return_request_id=return_request_id,
    )


@login_required
@require_POST
def return_receive(request, return_request_id):
    _require_return_access(request.user)

    _get_return_or_404(return_request_id=return_request_id)

    items = _zip_post_lists(
        request,
        ["return_item_id", "quantity"],
    )

    if items is None:
        messages.error(request, "بيانات الاستلام غير صحيحة.")
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    try:
        receive_return_items(
            receiver=request.user,
            return_request_id=return_request_id,
            items=items,
            note=request.POST.get("note", ""),
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    messages.success(request, "تم تسجيل الاستلام بنجاح.")
    return redirect(
        "returns:manage_detail",
        return_request_id=return_request_id,
    )


@login_required
@require_POST
def return_inspect(request, receipt_id):
    _require_return_access(request.user)

    items = _zip_post_lists(
        request,
        [
            "receipt_item_id",
            "inspected_quantity",
            "damaged_quantity",
            "restock_eligible_quantity",
        ],
    )

    if items is None:
        messages.error(request, "بيانات الفحص غير صحيحة.")
        return redirect("returns:manage_list")

    try:
        record_inspection(
            inspector=request.user,
            receipt_id=receipt_id,
            items=items,
            note=request.POST.get("note", ""),
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect("returns:manage_list")

    messages.success(request, "تم تسجيل الفحص بنجاح.")
    return redirect("returns:manage_list")


@login_required
@require_POST
def return_restock(request):
    _require_return_access(request.user)

    inspection_item_ids = request.POST.getlist("inspection_item_ids")

    if not inspection_item_ids:
        messages.error(request, "يجب تحديد عناصر لإعادة التخزين.")
        return redirect("returns:manage_list")

    try:
        apply_restock(
            actor=request.user,
            inspection_item_ids=inspection_item_ids,
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect("returns:manage_list")

    messages.success(request, "تمت إعادة التخزين بنجاح.")
    return redirect("returns:manage_list")


@login_required
@require_POST
def return_settle(request, return_request_id):
    _require_return_access(request.user)

    _get_return_or_404(return_request_id=return_request_id)

    try:
        settle_refund(
            actor=request.user,
            return_request_id=return_request_id,
            amount=request.POST.get("amount", ""),
            note=request.POST.get("note", ""),
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    messages.success(request, "تمت تسوية المبلغ بنجاح.")
    return redirect(
        "returns:manage_detail",
        return_request_id=return_request_id,
    )


@login_required
@require_POST
def return_close(request, return_request_id):
    _require_return_access(request.user)

    _get_return_or_404(return_request_id=return_request_id)

    try:
        close_return_request(
            actor=request.user,
            return_request_id=return_request_id,
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect(
            "returns:manage_detail",
            return_request_id=return_request_id,
        )

    messages.success(request, "تم إغلاق طلب المرتجع.")
    return redirect(
        "returns:manage_detail",
        return_request_id=return_request_id,
    )