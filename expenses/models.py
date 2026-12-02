from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class Expense(models.Model):
    category = models.CharField(
        "التصنيف",
        max_length=64,
    )

    description = models.CharField(
        "الوصف",
        max_length=255,
    )

    amount = models.DecimalField(
        "المبلغ",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    expense_date = models.DateField(
        "التاريخ",
        db_index=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="expenses",
        verbose_name="المستخدم",
    )

    notes = models.TextField(
        "ملاحظات",
        blank=True,
    )

    is_archived = models.BooleanField(
        "مؤرشف",
        default=False,
        db_index=True,
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        "آخر تحديث",
        auto_now=True,
    )

    class Meta:
        verbose_name = "مصروف"
        verbose_name_plural = "المصروفات"
        ordering = ["-expense_date", "-id"]
        indexes = [
            models.Index(
                fields=["is_archived", "-expense_date"],
                name="expense_archived_date_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="expense_amount_positive",
            ),
        ]

    def __str__(self):
        return f"{self.category} - {self.amount}"