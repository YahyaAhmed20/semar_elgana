from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from cloudinary_storage.storage import MediaCloudinaryStorage

_cloudinary_storage = MediaCloudinaryStorage()

from inventory.models import StockMovement


class ReturnRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "طلب جديد"
        UNDER_REVIEW = "under_review", "قيد المراجعة"
        APPROVED = "approved", "مقبول"
        REJECTED = "rejected", "مرفوض"
        REFUNDED = "refunded", "تم رد المبلغ"
        SETTLED = "settled", "تمت التسوية"
        CLOSED = "closed", "مغلق"

    class OwnerDecision(models.TextChoices):
        PENDING = "pending", "قيد الانتظار"
        APPROVED = "approved", "موافق"
        REJECTED = "rejected", "مرفوض"

    reference_number = models.CharField(
        "الرقم المرجعي",
        max_length=64,
        unique=True,
    )

    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="return_requests",
        verbose_name="الطلب",
    )

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="return_requests",
        verbose_name="العميل",
    )

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_return_requests",
        verbose_name="مقدّم الطلب",
    )

    general_reason = models.CharField(
        "السبب العام",
        max_length=255,
        blank=True,
    )

    description = models.TextField(
        "الوصف",
        blank=True,
    )

    status = models.CharField(
        "الحالة",
        max_length=20,
        choices=Status.choices,
        default=Status.REQUESTED,
        db_index=True,
    )

    owner_decision = models.CharField(
        "قرار المالك",
        max_length=20,
        choices=OwnerDecision.choices,
        default=OwnerDecision.PENDING,
        db_index=True,
    )

    approved_amount = models.DecimalField(
        "المبلغ المعتمد",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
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
        verbose_name = "طلب مرتجع"
        verbose_name_plural = "طلبات المرتجعات"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(approved_amount__isnull=True)
                    | Q(approved_amount__gte=0)
                ),
                name="return_request_amount_nonnegative",
            ),
        ]

    def __str__(self):
        return self.reference_number


class ReturnItem(models.Model):
    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="طلب المرتجع",
    )

    order_item = models.ForeignKey(
        "orders.OrderItem",
        on_delete=models.PROTECT,
        related_name="return_items",
        verbose_name="عنصر الطلب",
    )

    requested_quantity = models.DecimalField(
        "الكمية المطلوبة",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )

    approved_quantity = models.DecimalField(
        "الكمية المعتمدة",
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )

    unit_value_snapshot = models.DecimalField(
        "قيمة الوحدة (Snapshot)",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
    )

    class Meta:
        verbose_name = "عنصر مرتجع"
        verbose_name_plural = "عناصر المرتجعات"
        constraints = [
            models.CheckConstraint(
                condition=Q(requested_quantity__gt=0),
                name="return_item_requested_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(approved_quantity__isnull=True)
                    | (
                        Q(approved_quantity__gte=0)
                        & Q(approved_quantity__lte=F("requested_quantity"))
                    )
                ),
                name="return_item_approved_within_requested",
            ),
            models.UniqueConstraint(
                fields=["return_request", "order_item"],
                name="unique_return_item_per_request",
            ),
        ]

    def __str__(self):
        return f"{self.return_request_id} - {self.order_item_id}"


class ReturnReceipt(models.Model):
    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="receipts",
        verbose_name="طلب المرتجع",
    )

    received_at = models.DateTimeField(
        "تاريخ الاستلام",
        auto_now_add=True,
    )

    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="received_return_receipts",
        verbose_name="المستلم",
    )

    note = models.TextField(
        "ملاحظة",
        blank=True,
    )

    class Meta:
        verbose_name = "استلام مرتجع"
        verbose_name_plural = "استلامات المرتجعات"
        ordering = ["-received_at", "-id"]

    def __str__(self):
        return f"Receipt #{self.pk} - {self.return_request_id}"


class ReturnReceiptItem(models.Model):
    receipt = models.ForeignKey(
        ReturnReceipt,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="الاستلام",
    )

    return_item = models.ForeignKey(
        ReturnItem,
        on_delete=models.PROTECT,
        related_name="receipt_items",
        verbose_name="عنصر المرتجع",
    )

    received_quantity = models.DecimalField(
        "الكمية المستلمة",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )

    class Meta:
        verbose_name = "عنصر استلام"
        verbose_name_plural = "عناصر الاستلام"
        constraints = [
            models.CheckConstraint(
                condition=Q(received_quantity__gt=0),
                name="return_receipt_item_positive",
            ),
            models.UniqueConstraint(
                fields=["receipt", "return_item"],
                name="unique_receipt_item_per_receipt",
            ),
        ]

    def __str__(self):
        return f"ReceiptItem #{self.pk}"


class ReturnInspection(models.Model):
    receipt = models.ForeignKey(
        ReturnReceipt,
        on_delete=models.PROTECT,
        related_name="inspections",
        verbose_name="الاستلام",
    )

    inspected_at = models.DateTimeField(
        "تاريخ الفحص",
        auto_now_add=True,
    )

    inspected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_return_inspections",
        verbose_name="الفاحص",
    )

    note = models.TextField(
        "ملاحظة",
        blank=True,
    )

    class Meta:
        verbose_name = "فحص مرتجع"
        verbose_name_plural = "فحوصات المرتجعات"
        ordering = ["-inspected_at", "-id"]

    def __str__(self):
        return f"Inspection #{self.pk}"


class ReturnInspectionItem(models.Model):
    inspection = models.ForeignKey(
        ReturnInspection,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="الفحص",
    )

    receipt_item = models.ForeignKey(
        ReturnReceiptItem,
        on_delete=models.PROTECT,
        related_name="inspection_items",
        verbose_name="عنصر الاستلام",
    )

    inspected_quantity = models.DecimalField(
        "الكمية المفحوصة",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0"))],
    )

    damaged_quantity = models.DecimalField(
        "الكمية التالفة",
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000"),
        validators=[MinValueValidator(Decimal("0"))],
    )

    restock_eligible_quantity = models.DecimalField(
        "الكمية الصالحة لإعادة التخزين",
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000"),
        validators=[MinValueValidator(Decimal("0"))],
    )

    class Meta:
        verbose_name = "عنصر فحص"
        verbose_name_plural = "عناصر الفحص"
        constraints = [
            models.CheckConstraint(
                condition=Q(inspected_quantity__gt=0),
                name="return_inspection_item_positive",
            ),
            models.CheckConstraint(
                condition=Q(damaged_quantity__gte=0),
                name="return_inspection_damaged_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(restock_eligible_quantity__gte=0),
                name="return_inspection_restock_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(damaged_quantity__lte=F("inspected_quantity")),
                name="return_inspection_damaged_within_inspected",
            ),
            models.CheckConstraint(
                condition=Q(
                    restock_eligible_quantity__lte=(
                        F("inspected_quantity") - F("damaged_quantity")
                    )
                ),
                name="return_inspection_restock_within_undamaged",
            ),
            models.UniqueConstraint(
                fields=["inspection", "receipt_item"],
                name="unique_inspection_item_per_inspection",
            ),
        ]

    def __str__(self):
        return f"InspectionItem #{self.pk}"


class ReturnRestockMovement(models.Model):
    inspection_item = models.ForeignKey(
        ReturnInspectionItem,
        on_delete=models.PROTECT,
        related_name="restock_movements",
        verbose_name="عنصر الفحص",
    )

    stock_movement = models.OneToOneField(
        StockMovement,
        on_delete=models.PROTECT,
        related_name="return_restock",
        verbose_name="حركة المخزون",
    )

    quantity = models.DecimalField(
        "الكمية",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
    )

    class Meta:
        verbose_name = "حركة إعادة مخزون مرتجع"
        verbose_name_plural = "حركات إعادة مخزون المرتجعات"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="return_restock_quantity_positive",
            ),
        ]

    def __str__(self):
        return f"Restock #{self.pk}"


class ReturnImage(models.Model):
    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="images",
        verbose_name="طلب المرتجع",
    )

    image = models.ImageField(
        "الصورة",
        upload_to="returns/",
        storage=_cloudinary_storage,
    )

    alt_text = models.CharField(
        "النص البديل",
        max_length=255,
        blank=True,
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
    )

    class Meta:
        verbose_name = "صورة مرتجع"
        verbose_name_plural = "صور المرتجعات"
        ordering = ["id"]

    def __str__(self):
        return f"ReturnImage #{self.pk}"


class Refund(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "نقدي"

    class Status(models.TextChoices):
        PENDING = "pending", "معلق"
        SETTLED = "settled", "منفّذ"

    return_request = models.ForeignKey(
        ReturnRequest,
        on_delete=models.PROTECT,
        related_name="refunds",
        verbose_name="طلب المرتجع",
    )

    amount = models.DecimalField(
        "المبلغ",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    method = models.CharField(
        "طريقة التسوية",
        max_length=20,
        choices=Method.choices,
        default=Method.CASH,
    )

    status = models.CharField(
        "حالة التسوية",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_refunds",
        verbose_name="المستخدم المنفّذ",
    )

    note = models.TextField(
        "ملاحظة",
        blank=True,
    )

    created_at = models.DateTimeField(
        "تاريخ الإنشاء",
        auto_now_add=True,
    )

    class Meta:
        verbose_name = "تسوية مبلغ"
        verbose_name_plural = "تسويات المبالغ"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="refund_amount_positive",
            ),
        ]

    def __str__(self):
        return f"Refund #{self.pk} - {self.return_request_id}"