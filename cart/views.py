
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_customer

from .services import (
    add_item,
    get_cart_summary,
    remove_item,
    update_item_quantity,
)


@login_required
def cart_detail(request):
    if not is_customer(request.user):
        raise PermissionDenied(
            "سلة المشتريات متاحة للعملاء فقط."
        )

    context = get_cart_summary(user=request.user)

    return render(request, "cart/cart_detail.html", context)


@login_required
@require_POST
def cart_add_item(request):
    try:
        variant_id = int(request.POST.get("variant_id", ""))
        quantity = request.POST.get("quantity", "1")

        add_item(
            user=request.user,
            variant_id=variant_id,
            quantity=quantity,
        )

        messages.success(request, "تمت إضافة المنتج إلى السلة.")

    except (ValueError, ValidationError) as exc:
        messages.error(request, str(exc))

    except PermissionDenied:
        raise

    return redirect("cart:detail")


@login_required
@require_POST
def cart_update_item(request, item_id):
    try:
        quantity = request.POST.get("quantity", "")

        update_item_quantity(
            user=request.user,
            item_id=item_id,
            quantity=quantity,
        )

        messages.success(request, "تم تحديث الكمية.")

    except (ValueError, ValidationError) as exc:
        messages.error(request, str(exc))

    except PermissionDenied:
        raise

    return redirect("cart:detail")


@login_required
@require_POST
def cart_remove_item(request, item_id):
    try:
        remove_item(
            user=request.user,
            item_id=item_id,
        )

        messages.success(request, "تم حذف المنتج من السلة.")

    except ValidationError as exc:
        messages.error(request, str(exc))

    except PermissionDenied:
        raise

    return redirect("cart:detail")
