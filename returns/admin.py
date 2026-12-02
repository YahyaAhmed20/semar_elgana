from django.contrib import admin
from django.utils.html import format_html

from .models import ReturnImage


@admin.register(ReturnImage)
class ReturnImageAdmin(admin.ModelAdmin):
    list_display = ("image_preview", "return_request", "alt_text")
    readonly_fields = ("image_preview",)
    search_fields = ("return_request__reference_number", "alt_text")

    @admin.display(description="الصورة")
    def image_preview(self, obj):
        if obj.image:
            return format_html(
                '<img src="{}" style="max-width:120px;border-radius:8px;" alt="{}">',
                obj.image.url,
                obj.alt_text or "",
            )
        return "—"