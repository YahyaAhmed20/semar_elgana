from django.contrib import admin

# Register your models here.
from django.contrib import admin

from .models import Address


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = (
        "recipient_name",
        "user",
        "phone",
        "delivery_zone",
        "is_default",
        "is_active",
        "updated_at",
    )
    list_filter = (
        "delivery_zone",
        "is_default",
        "is_active",
    )
    search_fields = (
        "recipient_name",
        "phone",
        "user__email",
        "address_details",
    )
    ordering = ("-is_default", "-updated_at")
    readonly_fields = ("created_at", "updated_at")