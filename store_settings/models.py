from django.db import models
from django.db.models import Q
from cloudinary_storage.storage import MediaCloudinaryStorage

_cloudinary_storage = MediaCloudinaryStorage()


class StoreSettings(models.Model):
    store_name = models.CharField(
        "اسم المتجر",
        max_length=150,
    )

    logo = models.ImageField(
        "الشعار",
        upload_to="store/",
        storage=_cloudinary_storage,
        blank=True,
    )

    hero_image = models.ImageField(
        "صورة الصفحة الرئيسية",
        upload_to="store/",
        storage=_cloudinary_storage,
        blank=True,
    )

    phone = models.CharField(
        "الهاتف",
        max_length=30,
        blank=True,
    )

    email = models.EmailField(
        "البريد الإلكتروني",
        blank=True,
    )

    address = models.TextField(
        "العنوان",
        blank=True,
    )

    working_hours = models.TextField(
        "أوقات العمل",
        blank=True,
    )

    accepts_orders = models.BooleanField(
        "استقبال الطلبات",
        default=True,
    )

    policies = models.TextField(
        "سياسات المتجر",
        blank=True,
    )

    primary_color = models.CharField(
        "اللون الأساسي",
        max_length=7,
        default="#2E7D32",
    )

    secondary_color = models.CharField(
        "اللون الثانوي",
        max_length=7,
        default="#F57C00",
    )

    is_active = models.BooleanField(
        "نشط",
        default=True,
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
        verbose_name = "إعدادات المتجر"
        verbose_name_plural = "إعدادات المتجر"
        constraints = [
            models.UniqueConstraint(
                fields=["is_active"],
                condition=Q(is_active=True),
                name="one_active_store_settings",
            ),
        ]

    def __str__(self):
        return self.store_name