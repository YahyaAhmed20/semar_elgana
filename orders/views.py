
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from customers.models import Address
from cart.services import get_cart_summary
from .services import checkout
from django.views.decorators.http import require_http_methods
from accounts.permissions import (
    is_customer,
    is_store_owner,
    is_store_staff,
)

from .selectors import (
    get_all_orders,
    get_customer_orders,
    get_order_by_id,
)
from .services import (
    CUSTOMER_CANCELLABLE_STATUSES,
    cancel_order_by_customer,
    transition_order_status,
)


@login_required
def order_list(request):
    if is_customer(request.user):
        orders = get_customer_orders(customer=request.user)
        template_name = "orders/customer_order_list.html"

    elif (
        is_store_owner(request.user)
        or is_store_staff(request.user)
    ):
        orders = get_all_orders()
        template_name = "orders/management_order_list.html"

    else:
        raise PermissionDenied(
            "ليس لديك صلاحية عرض الطلبات."
        )

    return render(
        request,
        template_name,
        {"orders": orders},
    )


@login_required
def order_detail(request, order_id):
    if not (
        is_customer(request.user)
        or is_store_owner(request.user)
        or is_store_staff(request.user)
    ):
        raise PermissionDenied(
            "ليس لديك صلاحية عرض تفاصيل الطلب."
        )

    order = get_order_by_id(order_id=order_id)

    if order is None:
        raise Http404("الطلب غير موجود.")

    if (
        is_customer(request.user)
        and order.customer_id != request.user.pk
    ):
        raise Http404("الطلب غير موجود.")

    can_manage = (
        is_store_owner(request.user)
        or is_store_staff(request.user)
    )

    can_cancel = (
        is_customer(request.user)
        and order.customer_id == request.user.pk
        and order.status in CUSTOMER_CANCELLABLE_STATUSES
    )

    return render(
        request,
        "orders/order_detail.html",
        {
            "order": order,
            "can_manage": can_manage,
            "can_cancel": can_cancel,
        },
    )


@login_required
@require_POST
def order_update_status(request, order_id):
    if not (
        is_store_owner(request.user)
        or is_store_staff(request.user)
    ):
        raise PermissionDenied(
            "ليس لديك صلاحية تغيير حالة الطلب."
        )

    order = get_order_by_id(order_id=order_id)

    if order is None:
        raise Http404("الطلب غير موجود.")

    new_status = request.POST.get("status", "")
    reason = request.POST.get("reason", "")

    try:
        transition_order_status(
            order_id=order.pk,
            new_status=new_status,
            performed_by=request.user,
            reason=reason,
        )

    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))

    else:
        messages.success(
            request,
            "تم تحديث حالة الطلب بنجاح.",
        )

    return redirect(
        "orders:detail",
        order_id=order.pk,
    )


@login_required
@require_POST
def order_cancel(request, order_id):
    if not is_customer(request.user):
        raise PermissionDenied(
            "إلغاء الطلب متاح للعملاء فقط."
        )

    order = get_order_by_id(order_id=order_id)

    if order is None or order.customer_id != request.user.pk:
        raise Http404("الطلب غير موجود.")

    try:
        cancel_order_by_customer(
            order_id=order.pk,
            customer=request.user,
            reason=request.POST.get("reason", ""),
        )

    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))

    except PermissionDenied:
        messages.error(
            request,
            "ليس لديك صلاحية إلغاء هذا الطلب.",
        )

    else:
        messages.success(
            request,
            "تم إلغاء الطلب بنجاح.",
        )

    return redirect(
        "orders:detail",
        order_id=order.pk,
    )


@login_required
@require_http_methods(["GET", "POST"])
def checkout_view(request):
    if not is_customer(request.user):
        raise PermissionDenied(
            "إتمام الطلب متاح للعملاء فقط."
        )

    if request.method == "POST":
        try:
            order = checkout(
                user=request.user,
                address_id=request.POST.get("address_id"),
                customer_notes=request.POST.get(
                    "customer_notes", ""
                ),
            )

        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("orders:checkout")

        messages.success(
            request,
            "تم إنشاء طلبك بنجاح.",
        )

        return redirect(
            "orders:detail",
            order_id=order.pk,
        )

    addresses = (
        Address.objects
        .filter(
            user=request.user,
            is_active=True,
        )
        .select_related("delivery_zone")
    )

    cart_summary = get_cart_summary(user=request.user)

    return render(
        request,
        "orders/checkout.html",
        {
            "addresses": addresses,
            **cart_summary,
        },
    )


@login_required
def order_status_json(request):
    if not is_customer(request.user):
        raise PermissionDenied(
            "بيانات حالات الطلبات متاحة للعملاء فقط."
        )

    orders = get_customer_orders(customer=request.user)

    data = [
        {
            "id": order.id,
            "status": order.status,
            "status_display": order.get_status_display(),
        }
        for order in orders
    ]

    return JsonResponse({"orders": data})