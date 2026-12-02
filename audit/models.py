from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", "إنشاء"
        UPDATE = "update", "تعديل"
        DELETE = "delete", "حذف"
        STATUS_CHANGE = "status_change", "تغيير حالة"
        CANCEL = "cancel", "إلغاء"
        REFUND = "refund", "تسوية مبلغ"
        RESTOCK = "restock", "إعادة تخزين"
        SETTINGS_UPDATE = "settings_update", "تحديث إعدادات"
        LOGIN = "login", "تسجيل دخول"
        OTHER = "other", "أخرى"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
        verbose_name="المستخدم",
    )

    action = models.CharField(
        "نوع العملية",
        max_length=32,
        choices=Action.choices,
        db_index=True,
    )

    entity = models.CharField(
        "الكيان",
        max_length=100,
        db_index=True,
    )

    entity_id = models.CharField(
        "معرّف الكيان",
        max_length=64,
        blank=True,
    )

    summary = models.TextField(
        "ملخص آمن",
        blank=True,
    )

    ip_address = models.GenericIPAddressField(
        "عنوان IP",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        "التاريخ",
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        verbose_name = "سجل تدقيق"
        verbose_name_plural = "سجلات التدقيق"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["entity", "entity_id"],
                name="audit_entity_idx",
            ),
        ]

    def __str__(self):
        return f"{self.action} {self.entity}:{self.entity_id}"