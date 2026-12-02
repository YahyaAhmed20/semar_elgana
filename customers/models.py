from django.db import models
from django.db.models import Q

from accounts.models import User, UserRole
from delivery.models import DeliveryZone


class Address(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="addresses",
        limit_choices_to={"role": UserRole.CUSTOMER},
        verbose_name="العميل",
    )
    recipient_name = models.CharField(
        "اسم المستلم",
        max_length=150,
    )
    phone = models.CharField(
        "رقم الهاتف",
        max_length=30,
    )
    delivery_zone = models.ForeignKey(
        "delivery.DeliveryZone",
        on_delete=models.SET_NULL,
        related_name="addresses",
        verbose_name="منطقة التوصيل",
        null=True,
        blank=True,
    )
    address_details = models.TextField("تفاصيل العنوان")
    landmark = models.CharField(
        "علامة مميزة",
        max_length=255,
        blank=True,
    )
    is_default = models.BooleanField(
        "العنوان الافتراضي",
        default=False,
    )
    is_active = models.BooleanField(
        "نشط",
        default=True,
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
        verbose_name = "عنوان عميل"
        verbose_name_plural = "عناوين العملاء"
        ordering = ["-is_default", "-updated_at"]
        indexes = [
            models.Index(
                fields=["user", "is_active"],
                name="address_user_active_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(is_default=True),
                name="unique_default_address_per_user",
            ),
        ]

    def __str__(self):
        zone = self.delivery_zone.name if self.delivery_zone else "بدون منطقة"
        return f"{self.recipient_name} - {zone}"