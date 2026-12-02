from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST, require_http_methods

from accounts.permissions import is_store_owner

from .selectors import get_expense_by_id, get_expenses
from .services import archive_expense, create_expense, update_expense


def _require_store_owner(user):
    if not is_store_owner(user):
        raise PermissionDenied(
            "إدارة المصروفات متاحة لمالك المتجر فقط."
        )


def _show_errors(request, error):
    if isinstance(error, PermissionDenied):
        messages.error(request, str(error))
        return

    if hasattr(error, "message_dict"):
        for field_errors in error.message_dict.values():
            for message in field_errors:
                messages.error(request, message)
        return

    for message in error.messages:
        messages.error(request, message)


def _get_expense_or_404(expense_id):
    expense = get_expense_by_id(expense_id=expense_id)

    if expense is None:
        raise Http404("Expense not found.")

    return expense


def _parse_amount(raw):
    try:
        return Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"amount": "المبلغ غير صالح."})


def _parse_date(raw):
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValidationError({"expense_date": "التاريخ غير صالح."})


def _create_fields_from_post(request):
    fields = {
        "category": request.POST.get("category", ""),
        "description": request.POST.get("description", ""),
        "amount": _parse_amount(request.POST.get("amount", "")),
        "expense_date": _parse_date(request.POST.get("expense_date", "")),
        "notes": request.POST.get("notes", ""),
    }
    return fields


def _update_fields_from_post(request):
    fields = {}

    if "category" in request.POST:
        fields["category"] = request.POST.get("category", "")
    if "description" in request.POST:
        fields["description"] = request.POST.get("description", "")
    if "amount" in request.POST:
        fields["amount"] = _parse_amount(request.POST.get("amount", ""))
    if "expense_date" in request.POST:
        fields["expense_date"] = _parse_date(
            request.POST.get("expense_date", "")
        )
    if "notes" in request.POST:
        fields["notes"] = request.POST.get("notes", "")

    return fields


@login_required
def expense_list(request):
    _require_store_owner(request.user)

    expenses = get_expenses()

    return render(
        request,
        "expenses/expense_list.html",
        {"expenses": expenses},
    )


@login_required
def expense_detail(request, expense_id):
    _require_store_owner(request.user)

    expense = _get_expense_or_404(expense_id)

    return render(
        request,
        "expenses/expense_detail.html",
        {"expense": expense},
    )


@login_required
@require_http_methods(["GET", "POST"])
def expense_create(request):
    _require_store_owner(request.user)

    if request.method == "POST":
        try:
            fields = _create_fields_from_post(request)
            expense = create_expense(actor=request.user, **fields)

        except (ValidationError, PermissionDenied) as error:
            _show_errors(request, error)
            return redirect("expenses:list")

        messages.success(request, "تم إنشاء المصروف بنجاح.")
        return redirect("expenses:detail", expense_id=expense.pk)

    return render(
        request,
        "expenses/expense_form.html",
        {"form_data": request.POST if request.method == "POST" else None},
    )


@login_required
@require_http_methods(["GET", "POST"])
def expense_update(request, expense_id):
    _require_store_owner(request.user)

    expense = _get_expense_or_404(expense_id)

    if request.method == "POST":
        try:
            fields = _update_fields_from_post(request)
            update_expense(
                actor=request.user,
                expense_id=expense.pk,
                **fields,
            )

        except (ValidationError, PermissionDenied) as error:
            _show_errors(request, error)
            return redirect(
                "expenses:detail",
                expense_id=expense.pk,
            )

        messages.success(request, "تم تحديث المصروف بنجاح.")
        return redirect("expenses:detail", expense_id=expense.pk)

    return render(
        request,
        "expenses/expense_form.html",
        {
            "expense": expense,
            "form_data": None,
        },
    )


@login_required
@require_POST
def expense_archive(request, expense_id):
    _require_store_owner(request.user)

    expense = _get_expense_or_404(expense_id)

    try:
        archive_expense(actor=request.user, expense_id=expense.pk)

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect("expenses:detail", expense_id=expense.pk)

    messages.success(request, "تمت أرشفة المصروف.")
    return redirect("expenses:list")