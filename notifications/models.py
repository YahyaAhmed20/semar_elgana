from django.conf import settings
from django.db import models
from django.db.models import Q


class Notification(models.Model):
    class Type(models.TextChoices):
        NEW_ORDER = "new_order", "طلب جديد"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="المستلم",
    )

    type = models.CharField(
        "نوع الإشعار",
        max_length=32,
        choices=Type.choices,
        db_index=True,
    )

    title = models.CharField(
        "العنوان",
        max_length=150,
    )

    body = models.TextField(
        "النص",
        blank=True,
    )

    is_read = models.BooleanField(
        "مقروء",
        default=False,
        db_index=True,
    )

    event_key = models.CharField(
        "مفتاح الحدث",
        max_length=100,
        blank=True,
        db_index=True,
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        verbose_name = "إشعار"
        verbose_name_plural = "الإشعارات"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["recipient", "-created_at"],
                name="notif_recipient_date_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "event_key"],
                condition=~Q(event_key=""),
                name="unique_notif_event_recipient",
            ),
        ]

    def __str__(self):
        return f"{self.recipient} - {self.get_type_display()}"


class TelegramDeliveryLog(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "قيد الانتظار"
        SENT = "sent", "تم الإرسال"
        FAILED = "failed", "فشل"

    class EventType(models.TextChoices):
        NEW_ORDER = "new_order", "طلب جديد"

    event_key = models.CharField(
        "مفتاح الحدث",
        max_length=100,
        unique=True,
    )

    event_type = models.CharField(
        "نوع الحدث",
        max_length=32,
        choices=EventType.choices,
        db_index=True,
    )

    chat_id = models.CharField(
        "معرّف المحادثة",
        max_length=64,
    )

    status = models.CharField(
        "حالة الإرسال",
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    attempts = models.PositiveIntegerField(
        "عدد المحاولات",
        default=0,
    )

    retryable = models.BooleanField(
        "قابل لإعادة المحاولة",
        default=True,
        db_index=True,
    )

    last_attempt_at = models.DateTimeField(
        "وقت آخر محاولة",
        null=True,
        blank=True,
    )

    sent_at = models.DateTimeField(
        "وقت النجاح",
        null=True,
        blank=True,
    )

    error_description = models.TextField(
        "وصف آمن للخطأ",
        blank=True,
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
        db_index=True,
    )

    updated_at = models.DateTimeField(
        "آخر تحديث",
        auto_now=True,
    )

    class Meta:
        verbose_name = "سجل تسليم Telegram"
        verbose_name_plural = "سجلات تسليم Telegram"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "last_attempt_at"],
                name="telegram_status_attempt_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(attempts__gte=0),
                name="telegram_attempts_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.event_key} - {self.get_status_display()}"