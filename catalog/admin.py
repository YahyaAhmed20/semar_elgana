from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils.html import format_html

from accounts.permissions import is_store_owner

from .models import (
    Category,
    Product,
    ProductImage,
    ProductVariant,
)
from .services import update_product, update_product_variant


def can_manage_catalog(request):
    user = request.user

    return bool(
        user.is_authenticated
        and user.is_active
        and (
            user.is_superuser
            or is_store_owner(user)
        )
    )


class CatalogAdminPermissionsMixin:
    def has_module_permission(self, request):
        return can_manage_catalog(request)

    def has_view_permission(self, request, obj=None):
        return can_manage_catalog(request)

    def has_add_permission(self, request):
        return can_manage_catalog(request)

    def has_change_permission(self, request, obj=None):
        return can_manage_catalog(request)

    def has_delete_permission(self, request, obj=None):
        return can_manage_catalog(request)


class CatalogInlinePermissionsMixin:
    def has_view_permission(self, request, obj=None):
        return can_manage_catalog(request)

    def has_add_permission(self, request, obj=None):
        return can_manage_catalog(request)

    def has_change_permission(self, request, obj=None):
        return can_manage_catalog(request)

    def has_delete_permission(self, request, obj=None):
        return can_manage_catalog(request)


@admin.register(Category)
class CategoryAdmin(CatalogAdminPermissionsMixin, admin.ModelAdmin):
    list_display = (
        "image_preview",
        "name",
        "parent",
        "is_active",
        "display_order",
    )
    readonly_fields = ("image_preview",)
    list_filter = (
        "is_active",
        "parent",
    )
    search_fields = (
        "name",
        "description",
        "slug",
    )
    list_editable = (
        "is_active",
        "display_order",
    )
    ordering = (
        "display_order",
        "name",
    )

    @admin.display(description="صورة التصنيف")
    def image_preview(self, obj):
        if obj.image:
            return format_html(
                '<img src="{}" style="max-width:120px;border-radius:8px;" alt="{}">',
                obj.image.url,
                obj.name,
            )
        return "—"


class ProductImageInline(
    CatalogInlinePermissionsMixin,
    admin.TabularInline,
):
    model = ProductImage
    extra = 1
    can_delete = True
    fields = (
        "image",
        "alt_text",
        "display_order",
    )


class ProductVariantInline(
    CatalogInlinePermissionsMixin,
    admin.TabularInline,
):
    model = ProductVariant
    extra = 1
    can_delete = False
    fields = (
        "option_name",
        "quantity_value",
        "unit",
        "sale_price",
        "cost_price",
        "is_available",
        "display_order",
    )
    readonly_fields = ("is_available",)


@admin.register(Product)
class ProductAdmin(CatalogAdminPermissionsMixin, admin.ModelAdmin):
    list_display = (
        "name",
        "category",
        "is_active",
        "is_featured",
        "display_order",
        "created_at",
    )
    list_filter = (
        "is_active",
        "is_featured",
        "category",
    )
    search_fields = (
        "name",
        "description",
        "slug",
    )
    list_editable = (
        "is_featured",
        "display_order",
    )
    readonly_fields = ("is_active",)
    ordering = (
        "display_order",
        "name",
    )
    inlines = (
        ProductImageInline,
        ProductVariantInline,
    )
    actions = (
        "publish_products",
        "unpublish_products",
    )

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="نشر المنتجات المحددة")
    def publish_products(self, request, queryset):
        published = 0
        skipped = 0

        for product in queryset:
            try:
                update_product(
                    user=request.user,
                    product_id=product.pk,
                    is_active=True,
                )
                published += 1
            except ValidationError:
                skipped += 1

        if published:
            self.message_user(
                request,
                f"تم نشر {published} منتج.",
                messages.SUCCESS,
            )

        if skipped:
            self.message_user(
                request,
                f"تعذر نشر {skipped} منتج لعدم وجود خيار بيع متاح.",
                messages.WARNING,
            )

    @admin.action(description="إلغاء نشر المنتجات المحددة")
    def unpublish_products(self, request, queryset):
        count = 0

        for product in queryset:
            update_product(
                user=request.user,
                product_id=product.pk,
                is_active=False,
            )
            count += 1

        self.message_user(
            request,
            f"تم إلغاء نشر {count} منتج.",
            messages.SUCCESS,
        )


@admin.register(ProductImage)
class ProductImageAdmin(
    CatalogAdminPermissionsMixin,
    admin.ModelAdmin,
):
    list_display = (
        "image_preview",
        "product",
        "alt_text",
        "display_order",
    )
    readonly_fields = ("image_preview",)
    search_fields = (
        "product__name",
        "alt_text",
    )
    list_filter = (
        "product__category",
    )

    @admin.display(description="الصورة")
    def image_preview(self, obj):
        if obj.image:
            return format_html(
                '<img src="{}" style="max-width:120px;border-radius:8px;" alt="{}">',
                obj.image.url,
                obj.alt_text or obj.product.name,
            )
        return "—"


@admin.register(ProductVariant)
class ProductVariantAdmin(
    CatalogAdminPermissionsMixin,
    admin.ModelAdmin,
):
    list_display = (
        "product",
        "option_name",
        "quantity_value",
        "unit",
        "sale_price",
        "cost_price",
        "is_available",
    )
    list_filter = (
        "is_available",
        "product__category",
    )
    search_fields = (
        "product__name",
        "option_name",
    )
    readonly_fields = ("is_available",)
    actions = (
        "enable_variants",
        "disable_variants",
    )

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="تفعيل خيارات البيع المحددة")
    def enable_variants(self, request, queryset):
        updated = 0

        for variant in queryset:
            update_product_variant(
                user=request.user,
                variant_id=variant.pk,
                is_available=True,
            )
            updated += 1

        self.message_user(
            request,
            f"تم تفعيل {updated} خيار بيع.",
            messages.SUCCESS,
        )

    @admin.action(description="تعطيل خيارات البيع المحددة")
    def disable_variants(self, request, queryset):
        updated = 0

        for variant in queryset:
            update_product_variant(
                user=request.user,
                variant_id=variant.pk,
                is_available=False,
            )
            updated += 1

        self.message_user(
            request,
            f"تم تعطيل {updated} خيار بيع.",
            messages.SUCCESS,
        )