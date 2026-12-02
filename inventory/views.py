
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.permissions import is_store_owner, is_store_staff

from .models import StockMovement
from .selectors import (
    get_inventory_items,
    get_manageable_variants,
    get_product_variant_by_id,
    get_stock_movements,
)
from .services import change_stock, update_low_stock_threshold


def _require_inventory_access(user):
    if not (
        is_store_owner(user)
        or is_store_staff(user)
    ):
        raise PermissionDenied(
            "You do not have permission to access inventory."
        )


def _get_variant_or_404(variant_id):
    variant = get_product_variant_by_id(
        variant_id=variant_id,
    )

    if variant is None:
        raise Http404("Product variant not found.")

    return variant


def _movement_form_context(*, form_data=None):
    return {
        "variants": get_manageable_variants(),
        "movement_types": StockMovement.MovementType.choices,
        "form_data": form_data,
    }


@login_required
def inventory_list(request):
    _require_inventory_access(request.user)

    low_stock_only = request.GET.get("low_stock") == "1"
    search = request.GET.get("search", "").strip()

    inventory_items = get_inventory_items(
        low_stock_only=low_stock_only,
        search=search,
    )

    return render(
        request,
        "inventory/inventory_list.html",
        {
            "inventory_items": inventory_items,
            "search": search,
            "low_stock_only": low_stock_only,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def stock_movement_create(request):
    _require_inventory_access(request.user)

    if request.method == "POST":
        variant_id = request.POST.get("variant_id", "").strip()
        variant = None

        if variant_id.isdigit():
            variant = get_product_variant_by_id(
                variant_id=int(variant_id),
            )

        if variant is None:
            messages.error(request, "Please select a valid product variant.")
        else:
            try:
                change_stock(
                    variant_id=variant.pk,
                    quantity=request.POST.get("quantity", ""),
                    movement_type=request.POST.get("movement_type", ""),
                    reason=request.POST.get("reason", ""),
                    reference=request.POST.get("reference", ""),
                    user=request.user,
                )

            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))

            else:
                messages.success(
                    request,
                    "Stock movement recorded successfully.",
                )
                return redirect("inventory:movements")

    return render(
        request,
        "inventory/stock_movement_form.html",
        _movement_form_context(
            form_data=request.POST if request.method == "POST" else None,
        ),
    )


@login_required
def stock_movement_list(request):
    _require_inventory_access(request.user)

    variant_id = request.GET.get("variant_id")
    selected_variant = None

    if variant_id:
        if not variant_id.isdigit():
            raise Http404("Invalid product variant.")

        selected_variant = _get_variant_or_404(
            int(variant_id),
        )

    movements = get_stock_movements(
        variant_id=selected_variant.pk if selected_variant else None,
        limit=100,
    )

    return render(
        request,
        "inventory/stock_movement_list.html",
        {
            "movements": movements,
            "selected_variant": selected_variant,
        },
    )



@login_required
@require_http_methods(["POST"])
def stock_threshold_update(request, variant_id):
    _require_inventory_access(request.user)

    variant = _get_variant_or_404(variant_id)

    try:
        update_low_stock_threshold(
            variant_id=variant.pk,
            threshold=request.POST.get("low_stock_threshold", ""),
            user=request.user,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(
            request,
            "تم تحديث حد تنبيه المخزون بنجاح.",
        )

    return redirect("inventory:list")
