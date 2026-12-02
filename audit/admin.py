from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "entity", "entity_id")
    list_filter = ("action", "entity", "created_at")
    search_fields = ("entity", "entity_id", "summary", "actor__email")
    readonly_fields = (
        "actor",
        "action",
        "entity",
        "entity_id",
        "summary",
        "ip_address",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return bool(
            request
            and getattr(request, "user", None)
            and request.user.is_authenticated
        )

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False