from django.contrib import admin
from django.utils.html import format_html

from .models import StoreSettings


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    list_display = ("logo_preview", "hero_preview", "store_name", "accepts_orders", "is_active", "updated_at")
    readonly_fields = ("logo_preview", "hero_preview")
    list_filter = ("accepts_orders", "is_active")
    search_fields = ("store_name", "phone", "email")

    @admin.display(description="شعار المتجر")
    def logo_preview(self, obj):
        if obj.logo:
            return format_html(
                '<img src="{}" style="max-width:120px;border-radius:8px;" alt="{}">',
                obj.logo.url,
                obj.store_name,
            )
        return "—"

    @admin.display(description="صورة الصفحة الرئيسية")
    def hero_preview(self, obj):
        if obj.hero_image:
            return format_html(
                '<img src="{}" style="max-width:160px;border-radius:8px;" alt="{}">',
                obj.hero_image.url,
                obj.store_name,
            )
        return "—"