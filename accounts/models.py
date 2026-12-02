from django.contrib.auth.models import AbstractUser
from django.db import models

from .managers import UserManager


class UserRole(models.TextChoices):
    CUSTOMER = "customer", "عميل"
    STORE_OWNER = "store_owner", "مالك المتجر"
    STAFF = "staff", "موظف"
    PLATFORM_DEVELOPER = "platform_developer", "مطور المنصة"


class User(AbstractUser):
    """
    مستخدم المشروع.
    البريد الإلكتروني هو معرّف تسجيل الدخول، ولا يوجد username.
    صلاحيات Django التقنية (is_staff / is_superuser) منفصلة عن دور العمل.
    """

    username = None
    email = models.EmailField("البريد الإلكتروني", unique=True)
    role = models.CharField(
        "الدور",
        max_length=32,
        choices=UserRole.choices,
        default=UserRole.CUSTOMER,
        db_index=True,
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "مستخدم"
        verbose_name_plural = "المستخدمون"
        ordering = ("email",)

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email

    @property
    def is_store_owner(self):
        return self.role == UserRole.STORE_OWNER

    @property
    def is_platform_developer(self):
        return self.role == UserRole.PLATFORM_DEVELOPER


class CustomerProfile(models.Model):
    """بيانات العميل الإضافية؛ العناوين ستنفذ في تطبيق customers."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="customer_profile",
        limit_choices_to={"role": UserRole.CUSTOMER},
        verbose_name="حساب المستخدم",
    )
    display_name = models.CharField("الاسم الظاهر", max_length=150, blank=True)
    phone = models.CharField("رقم الهاتف", max_length=30, blank=True)
    created_at = models.DateTimeField("تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField("آخر تحديث", auto_now=True)

    class Meta:
        verbose_name = "ملف عميل"
        verbose_name_plural = "ملفات العملاء"
        ordering = ("-created_at",)

    def __str__(self):
        return self.display_name or self.user.email
