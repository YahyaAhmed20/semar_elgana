from datetime import date, datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.permissions import is_store_owner

from .models import Expense

UPDATABLE_FIELDS = (
    "category",
    "description",
    "amount",
    "expense_date",
    "notes",
)


def _require_owner(actor):
    if not is_store_owner(actor):
        raise PermissionDenied(
            "إدارة المصروفات متاحة لمالك المتجر فقط."
        )


def _validate_text(value, field_name, *, max_length=None):
    if not isinstance(value, str):
        raise ValidationError({field_name: "القيمة يجب أن تكون نصًا."})

    value = value.strip()

    if not value:
        raise ValidationError({field_name: "هذا الحقل مطلوب."})

    if max_length is not None and len(value) > max_length:
        raise ValidationError({
            field_name: f"الحد الأقصى {max_length} حرفًا."
        })

    return value


def _validate_optional_text(value, field_name):
    if value is None:
        return ""

    if not isinstance(value, str):
        raise ValidationError({field_name: "القيمة يجب أن تكون نصًا."})

    return value.strip()


def _validate_amount(value):
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise ValidationError({"amount": "المبلغ يجب أن يكون رقمًا عشريًا."})

    if value <= 0:
        raise ValidationError({"amount": "المبلغ يجب أن يكون أكبر من صفر."})

    if value.as_tuple().exponent < -2:
        raise ValidationError({
            "amount": "المبلغ لا يقبل أكثر من منزلتين عشريتين."
        })

    _, digits, exponent = value.as_tuple()
    total_digits = len(digits) if exponent <= 0 else len(digits) + exponent

    if total_digits > 12:
        raise ValidationError({
            "amount": "المبلغ يتجاوز الحد الأقصى المسموح (12 رقمًا)."
        })

    return value


def _validate_expense_date(value):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValidationError({"expense_date": "التاريخ غير صالح."})

    return value


def _audit_summary(expense):
    return f"category={expense.category} date={expense.expense_date}"


@transaction.atomic
def create_expense(
    *,
    actor,
    category,
    description,
    amount,
    expense_date,
    notes="",
):
    _require_owner(actor)

    category = _validate_text(category, "category", max_length=64)
    description = _validate_text(description, "description", max_length=255)
    amount = _validate_amount(amount)
    expense_date = _validate_expense_date(expense_date)
    notes = _validate_optional_text(notes, "notes")

    expense = Expense.objects.create(
        category=category,
        description=description,
        amount=amount,
        expense_date=expense_date,
        created_by=actor,
        notes=notes,
        is_archived=False,
    )

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=actor,
        action=AuditLog.Action.CREATE,
        entity="expenses.Expense",
        entity_id=expense.pk,
        summary=_audit_summary(expense),
    )

    return expense


@transaction.atomic
def update_expense(*, actor, expense_id, **fields):
    _require_owner(actor)

    unknown = set(fields) - set(UPDATABLE_FIELDS)
    if unknown:
        raise ValidationError("حقول غير مدعومة للتحديث.")

    if not fields:
        raise ValidationError("لا توجد حقول لتحديثها.")

    expense = (
        Expense.objects
        .select_for_update()
        .filter(pk=expense_id, is_archived=False)
        .first()
    )

    if expense is None:
        raise ValidationError("المصروف غير موجود أو مؤرشف.")

    if "category" in fields:
        fields["category"] = _validate_text(
            fields["category"], "category", max_length=64
        )
    if "description" in fields:
        fields["description"] = _validate_text(
            fields["description"], "description", max_length=255
        )
    if "amount" in fields:
        fields["amount"] = _validate_amount(fields["amount"])
    if "expense_date" in fields:
        fields["expense_date"] = _validate_expense_date(
            fields["expense_date"]
        )
    if "notes" in fields:
        fields["notes"] = _validate_optional_text(fields["notes"], "notes")

    for name, value in fields.items():
        setattr(expense, name, value)

    expense.save(update_fields=list(fields) + ["updated_at"])

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=actor,
        action=AuditLog.Action.UPDATE,
        entity="expenses.Expense",
        entity_id=expense.pk,
        summary=_audit_summary(expense),
    )

    return expense


@transaction.atomic
def archive_expense(*, actor, expense_id):
    _require_owner(actor)

    expense = (
        Expense.objects
        .select_for_update()
        .filter(pk=expense_id)
        .first()
    )

    if expense is None:
        raise ValidationError("المصروف غير موجود.")

    if expense.is_archived:
        return expense

    expense.is_archived = True
    expense.save(update_fields=["is_archived", "updated_at"])

    from audit.models import AuditLog
    from audit.services import record_audit

    record_audit(
        actor=actor,
        action=AuditLog.Action.STATUS_CHANGE,
        entity="expenses.Expense",
        entity_id=expense.pk,
        summary=_audit_summary(expense),
    )

    return expense