from django.contrib import admin

from .models import StoreSettings


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    list_display = ("store_name", "accepts_orders", "is_active", "updated_at")
    list_filter = ("accepts_orders", "is_active")
    search_fields = ("store_name", "phone", "email")