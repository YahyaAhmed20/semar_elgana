from django.contrib import admin

# Register your models here.
from django.contrib import admin

from .models import DeliveryZone


@admin.register(DeliveryZone)
class DeliveryZoneAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "delivery_fee",
        "minimum_order",
        "estimated_delivery_minutes",
        "is_active",
    )
    list_filter = ("is_active",)
    search_fields = ("name",)
    ordering = ("name",)
    list_editable = ("delivery_fee", "is_active")
    readonly_fields = ("created_at", "updated_at")