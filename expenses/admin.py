from django.contrib import admin

from accounts.permissions import is_store_owner

from .models import Expense


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = (
        "category",
        "amount",
        "expense_date",
        "is_archived",
        "created_by",
        "created_at",
    )
    list_filter = ("is_archived", "expense_date")
    search_fields = ("category", "description", "notes")
    readonly_fields = ("created_at", "updated_at")

    def _is_store_owner(self, request):
        return bool(
            request
            and getattr(request, "user", None)
            and is_store_owner(request.user)
        )

    def has_module_permission(self, request):
        return self._is_store_owner(request)

    def has_view_permission(self, request, obj=None):
        return self._is_store_owner(request)

    def has_add_permission(self, request):
        return self._is_store_owner(request)

    def has_change_permission(self, request, obj=None):
        return self._is_store_owner(request)

    def has_delete_permission(self, request, obj=None):
        return False