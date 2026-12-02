from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_store_owner

from .selectors import (
    get_all_categories_for_management,
    get_all_products_for_management,
    get_category_by_id_for_management,
    get_image_by_id_for_management,
    get_product_by_id_for_management,
    get_variant_by_id_for_management,
)
from .services import (
    create_category,
    create_product,
    create_product_image,
    create_product_variant,
    delete_product_image,
    update_category,
    update_product,
    update_product_image,
    update_product_variant,
)


def _require_owner(user):
    if not is_store_owner(user):
        raise PermissionDenied("إدارة الكتالوج متاحة لمالك المتجر فقط.")


def _show_errors(request, error):
    if isinstance(error, PermissionDenied):
        messages.error(request, str(error))
        return

    if hasattr(error, "message_dict"):
        for field_errors in error.message_dict.values():
            for field_error in field_errors:
                messages.error(request, field_error)
        return

    for message in error.messages:
        messages.error(request, message)


def _get_category_or_404(category_id):
    category = get_category_by_id_for_management(category_id)

    if category is None:
        raise Http404("التصنيف غير موجود.")

    return category


def _get_product_or_404(product_id):
    product = get_product_by_id_for_management(product_id)

    if product is None:
        raise Http404("المنتج غير موجود.")

    return product


def _get_variant_or_404(variant_id):
    variant = get_variant_by_id_for_management(variant_id)

    if variant is None:
        raise Http404("خيار البيع غير موجود.")

    return variant


def _get_image_or_404(image_id):
    image = get_image_by_id_for_management(image_id)

    if image is None:
        raise Http404("الصورة غير موجودة.")

    return image


def _parent_from_post(request):
    raw = request.POST.get("parent", "").strip()

    if not raw:
        return None

    if not raw.isdigit():
        raise ValidationError({"parent": "القسم الأب غير صالح."})

    return get_category_by_id_for_management(int(raw))


@login_required
def manage_dashboard(request):
    _require_owner(request.user)

    return render(
        request,
        "catalog/manage_dashboard.html",
        {
            "products_count": get_all_products_for_management().count(),
            "categories_count": get_all_categories_for_management().count(),
        },
    )


@login_required
def manage_category_list(request):
    _require_owner(request.user)

    return render(
        request,
        "catalog/manage_category_list.html",
        {"categories": get_all_categories_for_management()},
    )


@login_required
def manage_category_create(request):
    _require_owner(request.user)

    if request.method == "POST":
        try:
            create_category(
                user=request.user,
                name=request.POST.get("name", ""),
                description=request.POST.get("description", ""),
                image=request.FILES.get("image"),
                parent=_parent_from_post(request),
                is_active="is_active" in request.POST,
                display_order=int(request.POST.get("display_order") or 0),
                slug=request.POST.get("slug") or None,
            )

            messages.success(request, "تم إنشاء التصنيف بنجاح.")
            return redirect("catalog:manage_category_list")

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_category_form.html",
        {
            "categories": get_all_categories_for_management(),
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_category_update(request, category_id):
    _require_owner(request.user)

    category = _get_category_or_404(category_id)

    if request.method == "POST":
        changes = {
            "name": request.POST.get("name", ""),
            "description": request.POST.get("description", ""),
            "is_active": "is_active" in request.POST,
            "display_order": int(request.POST.get("display_order") or 0),
        }

        if request.FILES.get("image"):
            changes["image"] = request.FILES["image"]

        raw_parent = request.POST.get("parent", "").strip()
        if raw_parent:
            if not raw_parent.isdigit():
                messages.error(request, "القسم الأب غير صالح.")
                return redirect("catalog:manage_category_update", category_id=category_id)
            changes["parent"] = get_category_by_id_for_management(int(raw_parent))

        raw_slug = request.POST.get("slug") or None
        if raw_slug:
            changes["slug"] = raw_slug

        try:
            update_category(
                user=request.user,
                category_id=category.id,
                **changes,
            )

            messages.success(request, "تم تحديث التصنيف بنجاح.")
            return redirect("catalog:manage_category_list")

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_category_form.html",
        {
            "category": category,
            "categories": get_all_categories_for_management(),
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_product_list(request):
    _require_owner(request.user)

    return render(
        request,
        "catalog/manage_product_list.html",
        {"products": get_all_products_for_management()},
    )


@login_required
def manage_product_create(request):
    _require_owner(request.user)

    if request.method == "POST":
        raw_category = request.POST.get("category", "").strip()

        if not raw_category.isdigit():
            messages.error(request, "التصنيف غير صالح.")
            return redirect("catalog:manage_product_create")

        category = get_category_by_id_for_management(int(raw_category))

        if category is None:
            messages.error(request, "التصنيف غير موجود.")
            return redirect("catalog:manage_product_create")

        try:
            create_product(
                user=request.user,
                name=request.POST.get("name", ""),
                category=category,
                description=request.POST.get("description", ""),
                is_featured="is_featured" in request.POST,
                display_order=int(request.POST.get("display_order") or 0),
                slug=request.POST.get("slug") or None,
            )

            messages.success(request, "تم إنشاء المنتج كمسودة بنجاح.")
            return redirect("catalog:manage_product_list")

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_product_form.html",
        {
            "categories": get_all_categories_for_management(),
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_product_update(request, product_id):
    _require_owner(request.user)

    product = _get_product_or_404(product_id)

    if request.method == "POST":
        changes = {
            "name": request.POST.get("name", ""),
            "description": request.POST.get("description", ""),
            "is_active": "is_active" in request.POST,
            "is_featured": "is_featured" in request.POST,
            "display_order": int(request.POST.get("display_order") or 0),
        }

        raw_category = request.POST.get("category", "").strip()
        if raw_category.isdigit():
            changes["category"] = get_category_by_id_for_management(int(raw_category))

        raw_slug = request.POST.get("slug") or None
        if raw_slug:
            changes["slug"] = raw_slug

        try:
            update_product(
                user=request.user,
                product_id=product.id,
                **changes,
            )

            messages.success(request, "تم تحديث المنتج بنجاح.")
            return redirect("catalog:manage_product_list")

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_product_form.html",
        {
            "product": product,
            "categories": get_all_categories_for_management(),
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_variant_list(request, product_id):
    _require_owner(request.user)

    product = _get_product_or_404(product_id)

    return render(
        request,
        "catalog/manage_variant_list.html",
        {"product": product},
    )


@login_required
@require_POST
def manage_variant_toggle(request, variant_id):
    _require_owner(request.user)

    variant = _get_variant_or_404(variant_id)

    try:
        update_product_variant(
            user=request.user,
            variant_id=variant.id,
            is_available=not variant.is_available,
        )

        messages.success(request, "تم تحديث حالة خيار البيع.")

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)

    return redirect(
        "catalog:manage_variant_list",
        product_id=variant.product_id,
    )


@login_required
def manage_variant_create(request, product_id):
    _require_owner(request.user)

    product = _get_product_or_404(product_id)

    if request.method == "POST":
        try:
            create_product_variant(
                user=request.user,
                product=product,
                option_name=request.POST.get("option_name", ""),
                quantity_value=request.POST.get("quantity_value"),
                unit=request.POST.get("unit", ""),
                sale_price=request.POST.get("sale_price"),
                cost_price=request.POST.get("cost_price") or None,
                is_available="is_available" in request.POST,
                display_order=int(request.POST.get("display_order") or 0),
            )

            messages.success(request, "تمت إضافة خيار البيع بنجاح.")
            return redirect("catalog:manage_product_update", product_id=product.id)

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_variant_form.html",
        {
            "product": product,
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_variant_update(request, variant_id):
    _require_owner(request.user)

    variant = _get_variant_or_404(variant_id)

    if request.method == "POST":
        changes = {
            "option_name": request.POST.get("option_name", ""),
            "quantity_value": request.POST.get("quantity_value"),
            "unit": request.POST.get("unit", ""),
            "sale_price": request.POST.get("sale_price"),
            "is_available": "is_available" in request.POST,
            "display_order": int(request.POST.get("display_order") or 0),
        }

        raw_cost = request.POST.get("cost_price")
        changes["cost_price"] = raw_cost if raw_cost else None

        try:
            update_product_variant(
                user=request.user,
                variant_id=variant.id,
                **changes,
            )

            messages.success(request, "تم تحديث خيار البيع بنجاح.")
            return redirect(
                "catalog:manage_product_update",
                product_id=variant.product_id,
            )

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_variant_form.html",
        {
            "product": variant.product,
            "variant": variant,
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_image_create(request, product_id):
    _require_owner(request.user)

    product = _get_product_or_404(product_id)

    if request.method == "POST":
        try:
            create_product_image(
                user=request.user,
                product=product,
                image=request.FILES.get("image"),
                alt_text=request.POST.get("alt_text", ""),
                display_order=int(request.POST.get("display_order") or 0),
            )

            messages.success(request, "تمت إضافة الصورة بنجاح.")
            return redirect("catalog:manage_product_update", product_id=product.id)

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_image_form.html",
        {
            "product": product,
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
def manage_image_update(request, image_id):
    _require_owner(request.user)

    image = _get_image_or_404(image_id)

    if request.method == "POST":
        changes = {
            "alt_text": request.POST.get("alt_text", ""),
            "display_order": int(request.POST.get("display_order") or 0),
        }

        if request.FILES.get("image"):
            changes["image"] = request.FILES["image"]

        try:
            update_product_image(
                user=request.user,
                image_id=image.id,
                **changes,
            )

            messages.success(request, "تم تحديث الصورة بنجاح.")
            return redirect(
                "catalog:manage_product_update",
                product_id=image.product_id,
            )

        except (ValidationError, PermissionDenied, ValueError) as error:
            _show_errors(request, error)

    return render(
        request,
        "catalog/manage_image_form.html",
        {
            "product": image.product,
            "image": image,
            "form_data": request.POST if request.method == "POST" else None,
        },
    )


@login_required
@require_POST
def manage_image_delete(request, image_id):
    _require_owner(request.user)

    image = _get_image_or_404(image_id)

    try:
        delete_product_image(
            user=request.user,
            image_id=image.id,
        )

        messages.success(request, "تم حذف الصورة بنجاح.")

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)

    return redirect(
        "catalog:manage_product_update",
        product_id=image.product_id,
    )