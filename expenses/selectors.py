from .models import Expense


def get_expenses(*, limit=50, include_archived=False):
    capped = max(0, min(int(limit), 50))

    queryset = Expense.objects.all()

    if not include_archived:
        queryset = queryset.filter(is_archived=False)

    return list(
        queryset
        .select_related("created_by")
        .order_by("-expense_date", "-id")[:capped]
    )


def get_expense_by_id(*, expense_id, include_archived=False):
    queryset = Expense.objects.filter(pk=expense_id)

    if not include_archived:
        queryset = queryset.filter(is_archived=False)

    return queryset.select_related("created_by").first()