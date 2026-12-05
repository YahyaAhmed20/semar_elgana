from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Round


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "معلق"
        CONFIRMED = "confirmed", "مؤكد"
        PREPARING = "preparing", "قيد التجهيز"
        READY = "ready", "جاهز"
        OUT_FOR_DELIVERY = "out_for_delivery", "جاري التوصيل"
        DELIVERED = "delivered", "تم التسليم"
        CANCELLED = "cancelled", "ملغي"
        REJECTED = "rejected", "مرفوض"
        PARTIALLY_RETURNED = "partially_returned", "مرتجع جزئي"
        RETURNED = "returned", "مرتجع بالكامل"

    class PaymentMethod(models.TextChoices):
        CASH_ON_DELIVERY = "cash_on_delivery", "الدفع نقداً عند الاستلام"

    order_number = models.CharField(
        "رقم الطلب",
        max_length=32,
        unique=True,
        editable=False,
    )

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="العميل",
    )

    # Optional references to the original records.
    address = models.ForeignKey(
        "customers.Address",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="العنوان الأصلي",
    )

    delivery_zone = models.ForeignKey(
        "delivery.DeliveryZone",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="منطقة التوصيل الأصلية",
    )

    # Customer and delivery snapshots.
    customer_name = models.CharField(
        "اسم العميل وقت الطلب",
        max_length=150,
    )
    customer_email = models.EmailField(
        "البريد الإلكتروني وقت الطلب",
        blank=True,
    )
    recipient_name = models.CharField(
        "اسم المستلم",
        max_length=150,
    )
    phone = models.CharField(
        "رقم الهاتف",
        max_length=30,
    )
    address_details = models.TextField(
        "تفاصيل العنوان",
    )
    landmark = models.CharField(
        "علامة مميزة",
        max_length=255,
        blank=True,
    )
    delivery_zone_name = models.CharField(
        "اسم منطقة التوصيل",
        max_length=150,
    )

    delivery_fee = models.DecimalField(
        "رسوم التوصيل",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )

    subtotal = models.DecimalField(
        "إجمالي المنتجات قبل الخصم",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    discount_total = models.DecimalField(
        "إجمالي الخصومات",
        max_digits=12,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )
    grand_total = models.DecimalField(
        "الإجمالي النهائي",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )

    status = models.CharField(
        "حالة الطلب",
        max_length=25,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    stock_reserved = models.BooleanField(
        "تم حجز المخزون",
        default=False,
    )

    payment_method = models.CharField(
        "طريقة الدفع",
        max_length=30,
        choices=PaymentMethod.choices,
        default=PaymentMethod.CASH_ON_DELIVERY,
    )

    customer_notes = models.TextField(
        "ملاحظات العميل",
        blank=True,
    )

    created_at = models.DateTimeField(
        "تاريخ إنشاء الطلب",
        auto_now_add=True,
        db_index=True,
    )
    updated_at = models.DateTimeField(
        "آخر تحديث",
        auto_now=True,
    )

    class Meta:
        verbose_name = "طلب"
        verbose_name_plural = "الطلبات"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["customer", "-created_at"],
                name="order_customer_date_idx",
            ),
            models.Index(
                fields=["status", "-created_at"],
                name="order_status_date_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(delivery_fee__gte=0),
                name="order_delivery_fee_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0),
                name="order_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(discount_total__gte=0)
                & Q(discount_total__lte=F("subtotal")),
                name="order_discount_valid",
            ),
            models.CheckConstraint(
                condition=Q(grand_total__gte=0),
                name="order_grand_total_nonnegative",
            ),
            models.CheckConstraint(
            condition=Q(
                grand_total=Round(
                    F("subtotal")
                    - F("discount_total")
                    + F("delivery_fee"),
                    precision=2,
                )
            ),
            name="order_grand_total_consistent",
        ),
        ]

    def __str__(self):
        return self.order_number


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="الطلب",
    )

    # Optional references; snapshots remain the historical source.
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="المنتج الأصلي",
    )
    variant = models.ForeignKey(
        "catalog.ProductVariant",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="خيار البيع الأصلي",
    )

    product_name = models.CharField(
        "اسم المنتج وقت الطلب",
        max_length=200,
    )
    option_name = models.CharField(
        "اسم خيار البيع وقت الطلب",
        max_length=100,
    )
    quantity_value = models.DecimalField(
        "وزن أو كمية الوحدة",
        max_digits=10,
        decimal_places=3,
        validators=[MinValueValidator(0.001)],
    )
    unit = models.CharField(
        "وحدة القياس",
        max_length=30,
    )

    unit_price = models.DecimalField(
        "سعر الوحدة وقت الطلب",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    cost_price = models.DecimalField(
        "تكلفة الوحدة وقت الطلب",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    quantity = models.DecimalField(
        "الكمية بالكيلو",
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    
    
    stock_quantity_at_order = models.DecimalField(
        "كمية المخزون وقت الطلب",
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    stock_warning = models.BooleanField(
        "تحذير نقص المخزون وقت الطلب",
        default=False,
    )
    discount_amount = models.DecimalField(
        "خصم العنصر",
        max_digits=12,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )
    line_total = models.DecimalField(
        "إجمالي العنصر بعد الخصم",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )

    class Meta:
        verbose_name = "عنصر طلب"
        verbose_name_plural = "عناصر الطلب"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="order_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(quantity_value__gt=0),
                name="order_item_quantity_value_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0)
                & Q(discount_amount__gte=0)
                & Q(line_total__gte=0),
                name="order_item_amounts_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(cost_price__isnull=True)
                | Q(cost_price__gte=0),
                name="order_item_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(
                    discount_amount__lte=Round(
                        F("unit_price") * F("quantity"),
                        precision=2,
                    )
                ),
                name="order_item_discount_not_exceed_total",
            ),
            models.CheckConstraint(
                condition=Q(
                    line_total=(
                        Round(
                            F("unit_price") * F("quantity"),
                            precision=2,
                        )
                        - F("discount_amount")
                    )
                ),
                name="order_item_line_total_consistent",
            ),
        ]

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="status_history",
        verbose_name="الطلب",
    )

    previous_status = models.CharField(
        "الحالة السابقة",
        max_length=25,
        choices=Order.Status.choices,
        null=True,
        blank=True,
    )
    new_status = models.CharField(
        "الحالة الجديدة",
        max_length=25,
        choices=Order.Status.choices,
    )

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="performed_order_status_changes",
        verbose_name="منفذ التغيير",
    )

    reason = models.TextField(
        "سبب التغيير",
        blank=True,
    )

    created_at = models.DateTimeField(
        "تاريخ التغيير",
        auto_now_add=True,
        db_index=True,
    )

    class Meta:
        verbose_name = "سجل حالة طلب"
        verbose_name_plural = "سجل حالات الطلبات"
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(
                fields=["order", "created_at"],
                name="order_history_date_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.order.order_number}: "
            f"{self.previous_status or '—'} → {self.new_status}"
        )


class OrderSequence(models.Model):
    date = models.DateField(
        unique=True,
        verbose_name="تاريخ التسلسل",
    )
    last_number = models.PositiveIntegerField(
        default=0,
        verbose_name="آخر رقم مستخدم",
    )

    class Meta:
        verbose_name = "تسلسل أرقام الطلبات"
        verbose_name_plural = "تسلسلات أرقام الطلبات"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(last_number__gte=0),
                name="order_sequence_number_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.date}: {self.last_number}"