import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.text import slugify

from accounts.models import UserRole

from .models import Category, Product, ProductImage, ProductVariant

logger = logging.getLogger(__name__)


def _save_instance_with_upload_cleanup(instance, image_field):
    uploaded_file = getattr(instance, image_field)

    is_new_upload = bool(
        uploaded_file
        and not uploaded_file._committed
    )

    try:
        instance.full_clean()
        instance.save()

    except Exception:
        if is_new_upload:
            saved_file = getattr(instance, image_field)

            if saved_file and saved_file._committed and saved_file.name:
                try:
                    saved_file.storage.delete(saved_file.name)
                except Exception:
                    logger.exception(
                        "Failed to clean up uploaded image after save failure: %s",
                        saved_file.name,
                    )

        raise


def _require_catalog_manager(user):
    if not user or not user.is_authenticated:
        raise PermissionDenied("يجب تسجيل الدخول أولاً.")

    if not user.is_active:
        raise PermissionDenied("الحساب غير نشط.")

    if not (
        user.is_superuser
        or user.role == UserRole.STORE_OWNER
    ):
        raise PermissionDenied(
            "لا تملك صلاحية إدارة الكتالوج."
        )


def _normalize_text(value, field_name):
    if not isinstance(value, str):
        raise ValidationError({
            field_name: "يجب إدخال نص صالح."
        })

    value = value.strip()

    if not value:
        raise ValidationError({
            field_name: "هذا الحقل مطلوب."
        })

    return value


def _validate_boolean(value, field_name):
    if not isinstance(value, bool):
        raise ValidationError({
            field_name: "يجب أن تكون القيمة صحيحة أو خاطئة."
        })


def _generate_unique_slug(
    model,
    value,
    instance=None,
    fallback="item",
):
    base_slug = slugify(value, allow_unicode=True)

    if not base_slug:
        base_slug = fallback

    queryset = model.objects.all()

    if instance and instance.pk:
        queryset = queryset.exclude(pk=instance.pk)

    candidate = base_slug
    counter = 2

    while queryset.filter(slug=candidate).exists():
        candidate = f"{base_slug}-{counter}"
        counter += 1

    return candidate


@transaction.atomic
def create_category(
    *,
    user,
    name,
    description="",
    image=None,
    parent=None,
    is_active=True,
    display_order=0,
    slug=None,
):
    _require_catalog_manager(user)

    name = _normalize_text(name, "name")

    if not isinstance(description, str):
        raise ValidationError({
            "description": "الوصف يجب أن يكون نصًا."
        })

    _validate_boolean(is_active, "is_active")

    if parent is not None:
        if not isinstance(parent, Category) or not parent.pk:
            raise ValidationError({
                "parent": "القسم الأب غير صالح."
            })

        parent = (
            Category.objects.select_for_update()
            .filter(pk=parent.pk)
            .first()
        )

        if parent is None:
            raise ValidationError({
                "parent": "القسم الأب غير موجود."
            })

    if slug is not None:
        slug = _normalize_text(slug, "slug")
        slug = _generate_unique_slug(Category, slug, fallback="category")
    else:
        slug = _generate_unique_slug(Category, name, fallback="category")

    category = Category(
        name=name,
        description=description.strip(),
        image=image,
        parent=parent,
        is_active=is_active,
        display_order=display_order,
        slug=slug,
    )

    _save_instance_with_upload_cleanup(
        category,
        "image",
    )

    return category


@transaction.atomic
def update_category(
    *,
    user,
    category_id,
    **changes,
):
    _require_catalog_manager(user)

    allowed_fields = {
        "name",
        "description",
        "image",
        "parent",
        "is_active",
        "display_order",
        "slug",
    }

    invalid_fields = set(changes) - allowed_fields

    if invalid_fields:
        raise ValidationError(
            "حقول غير مسموح بتعديلها: "
            + ", ".join(sorted(invalid_fields))
        )

    category = (
        Category.objects.select_for_update()
        .filter(pk=category_id)
        .first()
    )

    if category is None:
        raise ValidationError("القسم غير موجود.")

    if "name" in changes:
        changes["name"] = _normalize_text(
            changes["name"],
            "name",
        )

    if "description" in changes:
        if not isinstance(changes["description"], str):
            raise ValidationError({
                "description": "الوصف يجب أن يكون نصًا."
            })
        changes["description"] = changes["description"].strip()

    if "is_active" in changes:
        _validate_boolean(
            changes["is_active"],
            "is_active",
        )

    if "slug" in changes:
        changes["slug"] = _normalize_text(
            changes["slug"],
            "slug",
        )
        changes["slug"] = _generate_unique_slug(
            Category,
            changes["slug"],
            instance=category,
            fallback="category",
        )

    if "parent" in changes and changes["parent"] is not None:
        parent = changes["parent"]

        if not isinstance(parent, Category) or not parent.pk:
            raise ValidationError({
                "parent": "القسم الأب غير صالح."
            })

        parent = (
            Category.objects.select_for_update()
            .filter(pk=parent.pk)
            .first()
        )

        if parent is None:
            raise ValidationError({
                "parent": "القسم الأب غير موجود."
            })

        changes["parent"] = parent

    for field, value in changes.items():
        setattr(category, field, value)

    _save_instance_with_upload_cleanup(
        category,
        "image",
    )

    return category


@transaction.atomic
def create_product(
    *,
    user,
    name,
    category,
    description="",
    is_active=False,
    is_featured=False,
    display_order=0,
    slug=None,
):
    _require_catalog_manager(user)

    name = _normalize_text(name, "name")

    if not isinstance(description, str):
        raise ValidationError({
            "description": "الوصف يجب أن يكون نصًا."
        })

    _validate_boolean(is_active, "is_active")
    _validate_boolean(is_featured, "is_featured")

    if is_active:
        raise ValidationError({
            "is_active": (
                "يجب إنشاء المنتج كمسودة، "
                "وإضافة خيار بيع متاح قبل نشره."
            )
        })

    if not isinstance(category, Category) or not category.pk:
        raise ValidationError({
            "category": "التصنيف غير صالح."
        })

    category = (
        Category.objects.select_for_update()
        .filter(pk=category.pk)
        .first()
    )

    if category is None:
        raise ValidationError({
            "category": "التصنيف غير موجود."
        })

    if slug is not None:
        slug = _normalize_text(slug, "slug")
        slug = _generate_unique_slug(
            Product,
            slug,
            fallback="product",
        )
    else:
        slug = _generate_unique_slug(
            Product,
            name,
            fallback="product",
        )

    product = Product(
        name=name,
        category=category,
        description=description.strip(),
        is_active=is_active,
        is_featured=is_featured,
        display_order=display_order,
        slug=slug,
    )

    product.full_clean()
    product.save()

    return product


@transaction.atomic
def update_product(
    *,
    user,
    product_id,
    **changes,
):
    _require_catalog_manager(user)

    allowed_fields = {
        "name",
        "category",
        "description",
        "is_active",
        "is_featured",
        "display_order",
        "slug",
    }

    invalid_fields = set(changes) - allowed_fields

    if invalid_fields:
        raise ValidationError(
            "حقول غير مسموح بتعديلها: "
            + ", ".join(sorted(invalid_fields))
        )

    product = (
        Product.objects.select_for_update()
        .filter(pk=product_id)
        .first()
    )

    if product is None:
        raise ValidationError("المنتج غير موجود.")

    if changes.get("is_active") is True:
        has_available_variant = (
            product.variants.filter(is_available=True).exists()
        )
        if not has_available_variant:
            raise ValidationError({
                "is_active": (
                    "لا يمكن نشر المنتج دون خيار بيع متاح."
                )
            })

    if "name" in changes:
        changes["name"] = _normalize_text(
            changes["name"],
            "name",
        )

    if "description" in changes:
        if not isinstance(changes["description"], str):
            raise ValidationError({
                "description": "الوصف يجب أن يكون نصًا."
            })

        changes["description"] = changes["description"].strip()

    for field in ("is_active", "is_featured"):
        if field in changes:
            _validate_boolean(changes[field], field)

    if "category" in changes:
        category = changes["category"]

        if not isinstance(category, Category) or not category.pk:
            raise ValidationError({
                "category": "التصنيف غير صالح."
            })

        category = (
            Category.objects.select_for_update()
            .filter(pk=category.pk)
            .first()
        )

        if category is None:
            raise ValidationError({
                "category": "التصنيف غير موجود."
            })

        changes["category"] = category

    if "slug" in changes:
        slug = _normalize_text(changes["slug"], "slug")

        changes["slug"] = _generate_unique_slug(
            Product,
            slug,
            instance=product,
            fallback="product",
        )

    for field, value in changes.items():
        setattr(product, field, value)

    product.full_clean()
    product.save()

    return product


@transaction.atomic
def create_product_variant(
    *,
    user,
    product,
    option_name,
    quantity_value,
    unit,
    sale_price,
    cost_price=None,
    is_available=True,
    display_order=0,
):
    _require_catalog_manager(user)

    if not isinstance(product, Product) or not product.pk:
        raise ValidationError({
            "product": "المنتج غير صالح."
        })

    product = (
        Product.objects.select_for_update()
        .filter(pk=product.pk)
        .first()
    )

    if product is None:
        raise ValidationError({
            "product": "المنتج غير موجود."
        })

    option_name = _normalize_text(
        option_name,
        "option_name",
    )

    unit = _normalize_text(unit, "unit")

    _validate_boolean(is_available, "is_available")

    variant = ProductVariant(
        product=product,
        option_name=option_name,
        quantity_value=quantity_value,
        unit=unit,
        sale_price=sale_price,
        cost_price=cost_price,
        is_available=is_available,
        display_order=display_order,
    )

    variant.full_clean()
    variant.save()

    return variant


@transaction.atomic
def update_product_variant(
    *,
    user,
    variant_id,
    **changes,
):
    _require_catalog_manager(user)

    allowed_fields = {
        "option_name",
        "quantity_value",
        "unit",
        "sale_price",
        "cost_price",
        "is_available",
        "display_order",
    }

    invalid_fields = set(changes) - allowed_fields

    if invalid_fields:
        raise ValidationError(
            "حقول غير مسموح بتعديلها: "
            + ", ".join(sorted(invalid_fields))
        )

    product_id = (
        ProductVariant.objects
        .filter(pk=variant_id)
        .values_list("product_id", flat=True)
        .first()
    )

    if product_id is None:
        raise ValidationError("خيار البيع غير موجود.")

    product = (
        Product.objects.select_for_update()
        .filter(pk=product_id)
        .first()
    )

    if product is None:
        raise ValidationError("المنتج غير موجود.")

    variant = (
        ProductVariant.objects.select_for_update()
        .filter(pk=variant_id, product=product)
        .first()
    )

    if variant is None:
        raise ValidationError("خيار البيع غير موجود.")

    if "option_name" in changes:
        changes["option_name"] = _normalize_text(
            changes["option_name"],
            "option_name",
        )

    if "unit" in changes:
        changes["unit"] = _normalize_text(
            changes["unit"],
            "unit",
        )

    if "is_available" in changes:
        _validate_boolean(
            changes["is_available"],
            "is_available",
        )

    for field, value in changes.items():
        setattr(variant, field, value)

    variant.full_clean()
    variant.save()

    # إلغاء نشر المنتج إذا لم يعد لديه أي خيار بيع متاح.
    if (
        product.is_active
        and not product.variants.filter(is_available=True).exists()
    ):
        product.is_active = False
        product.save(update_fields=["is_active", "updated_at"])

    return variant


@transaction.atomic
def create_product_image(
    *,
    user,
    product,
    image,
    alt_text="",
    display_order=0,
):
    _require_catalog_manager(user)

    if not isinstance(product, Product) or not product.pk:
        raise ValidationError({
            "product": "المنتج غير صالح."
        })

    product = (
        Product.objects.select_for_update()
        .filter(pk=product.pk)
        .first()
    )

    if product is None:
        raise ValidationError({
            "product": "المنتج غير موجود."
        })

    if not isinstance(alt_text, str):
        raise ValidationError({
            "alt_text": "النص البديل يجب أن يكون نصًا."
        })

    product_image = ProductImage(
        product=product,
        image=image,
        alt_text=alt_text.strip(),
        display_order=display_order,
    )

    _save_instance_with_upload_cleanup(
        product_image,
        "image",
    )

    return product_image


@transaction.atomic
def update_product_image(
    *,
    user,
    image_id,
    **changes,
):
    _require_catalog_manager(user)

    allowed_fields = {
        "image",
        "alt_text",
        "display_order",
    }

    invalid_fields = set(changes) - allowed_fields

    if invalid_fields:
        raise ValidationError(
            "حقول غير مسموح بتعديلها: "
            + ", ".join(sorted(invalid_fields))
        )

    product_id = (
        ProductImage.objects
        .filter(pk=image_id)
        .values_list("product_id", flat=True)
        .first()
    )

    if product_id is None:
        raise ValidationError("الصورة غير موجودة.")

    product = (
        Product.objects.select_for_update()
        .filter(pk=product_id)
        .first()
    )

    if product is None:
        raise ValidationError("المنتج غير موجود.")

    product_image = (
        ProductImage.objects.select_for_update()
        .filter(pk=image_id, product=product)
        .first()
    )

    if product_image is None:
        raise ValidationError("الصورة غير موجودة.")

    if "alt_text" in changes:
        if not isinstance(changes["alt_text"], str):
            raise ValidationError({
                "alt_text": "النص البديل يجب أن يكون نصًا."
            })

        changes["alt_text"] = changes["alt_text"].strip()

    for field, value in changes.items():
        setattr(product_image, field, value)

    _save_instance_with_upload_cleanup(
        product_image,
        "image",
    )

    return product_image


@transaction.atomic
def delete_product_image(*, user, image_id):
    """
    حذف صورة منتج نهائيًا.

    يعيد استخدام آلية image_cleanup الموجودة: إشارة post_delete
    (cleanup_product_image) تجمع الملف وتتحقق من عدم استخدامه في سجل
    آخر (Category/ProductImage) قبل حذفه، فلا يُحذف ملف مستخدم.
    """

    _require_catalog_manager(user)

    product_image = (
        ProductImage.objects
        .select_for_update()
        .filter(pk=image_id)
        .first()
    )

    if product_image is None:
        raise ValidationError("الصورة غير موجودة.")

    product_image.delete()

    return True