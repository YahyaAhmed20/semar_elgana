from decimal import Decimal

from django.conf import settings
from django.db import models

from orders.models import Order
from store_settings.models import StoreSettings


class StoreCommissionRate(models.Model):
    """
    Commission rate the platform developer sets per store.

    A single active row per store. The default when unset is 5%.
    """

    store = models.OneToOneField(
        StoreSettings,
        on_delete=models.CASCADE,
        related_name="commission_rate",
        verbose_name="المتجر",
    )
    rate_percent = models.DecimalField(
        "نسبة العمولة %",
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commission_rate_updates",
        verbose_name="آخر تعديل بواسطة",
    )
    created_at = models.DateTimeField("تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField("آخر تحديث", auto_now=True)

    class Meta:
        verbose_name = "نسبة عمولة المتجر"
        verbose_name_plural = "نسب عمولات المتاجر"
        ordering = ("store__store_name",)

    def __str__(self):
        return f"{self.store.store_name}: {self.rate_percent}%"


class OrderCommission(models.Model):
    """
    Immutable commission snapshot accrued once when an order is delivered.

    OneToOne with the order guarantees the commission is recorded exactly once,
    even if the delivery callback is repeated. The rate and amount are snapshots
    so a later rate change never mutates historical commissions.
    """

    order = models.OneToOneField(
        Order,
        on_delete=models.CASCADE,
        related_name="commission",
        verbose_name="الطلب",
    )
    rate_percent = models.DecimalField(
        "نسبة العمولة وقت الاستحقاق %",
        max_digits=5,
        decimal_places=2,
    )
    commission_amount = models.DecimalField(
        "قيمة العمولة",
        max_digits=10,
        decimal_places=2,
    )
    created_at = models.DateTimeField("تاريخ الاستحقاق", auto_now_add=True)

    class Meta:
        verbose_name = "عمولة طلب"
        verbose_name_plural = "عمولات الطلبات"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.order.order_number}: {self.commission_amount}"


class CommissionPayout(models.Model):
    """
    A payment made by the store owner to the platform developer.

    Payouts are recorded separately from accruals so due vs paid vs remaining
    stay distinct, and partial payments are supported. Recording a payout never
    performs an electronic transfer.
    """

    developer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="commission_payouts",
        limit_choices_to={"role": "platform_developer"},
        verbose_name="المطور",
    )
    store = models.ForeignKey(
        StoreSettings,
        on_delete=models.PROTECT,
        related_name="commission_payouts",
        verbose_name="المتجر",
    )
    amount = models.DecimalField(
        "المبلغ المدفوع",
        max_digits=10,
        decimal_places=2,
    )
    period_start = models.DateField("بداية الفترة")
    period_end = models.DateField("نهاية الفترة")
    note = models.TextField("ملاحظة", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commission_payout_records",
        verbose_name="سجّل بواسطة",
    )
    created_at = models.DateTimeField("تاريخ التسجيل", auto_now_add=True)

    class Meta:
        verbose_name = "دفعة عمولة"
        verbose_name_plural = "دفعات العمولات"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.store.store_name}: {self.amount} ({self.period_start}→{self.period_end})"