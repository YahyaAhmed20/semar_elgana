from django.db import models

# Create your models here.
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class DeliveryZone(models.Model):
    name = models.CharField(
        "اسم المنطقة",
        max_length=150,
        unique=True,
    )
    delivery_fee = models.DecimalField(
        "رسوم التوصيل",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    minimum_order = models.DecimalField(
        "الحد الأدنى للطلب",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    estimated_delivery_minutes = models.PositiveIntegerField(
        "الوقت المتوقع للتوصيل بالدقائق",
        null=True,
        blank=True,
    )
    is_active = models.BooleanField(
        "نشطة",
        default=True,
        db_index=True,
    )
    created_at = models.DateTimeField("تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField("آخر تحديث", auto_now=True)

    class Meta:
        verbose_name = "منطقة توصيل"
        verbose_name_plural = "مناطق التوصيل"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(delivery_fee__gte=0),
                name="delivery_zone_fee_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(minimum_order__isnull=True)
                | Q(minimum_order__gte=0),
                name="delivery_zone_min_order_nonnegative",
            ),
        ]

    def __str__(self):
        return self.name