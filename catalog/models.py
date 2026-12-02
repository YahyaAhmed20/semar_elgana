from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from cloudinary_storage.storage import MediaCloudinaryStorage

from .validators import validate_catalog_image

_cloudinary_storage = MediaCloudinaryStorage()


class Category(models.Model):
    name = models.CharField(
        "اسم القسم",
        max_length=150,
    )
    description = models.TextField(
        "الوصف",
        blank=True,
    )
    image = models.ImageField(
        "صورة القسم",
        upload_to="catalog/categories/",
        storage=_cloudinary_storage,
        blank=True,
        validators=[validate_catalog_image],
    )
    parent = models.ForeignKey(
        "self",
        verbose_name="القسم الأب",
        on_delete=models.PROTECT,
        related_name="children",
        null=True,
        blank=True,
    )
    is_active = models.BooleanField(
        "نشط",
        default=True,
        db_index=True,
    )
    display_order = models.PositiveIntegerField(
        "ترتيب العرض",
        default=0,
    )
    slug = models.SlugField(
        "الرابط المختصر",
        max_length=180,
        unique=True,
        allow_unicode=True,
    )

    class Meta:
        verbose_name = "قسم"
        verbose_name_plural = "الأقسام"
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(
                fields=["is_active", "display_order"],
                name="category_active_order_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.parent_id is None:
            return

        if self.pk and self.parent_id == self.pk:
            raise ValidationError({
                "parent": "لا يمكن أن يكون القسم أبًا لنفسه."
            })

        ancestor = self.parent
        while ancestor is not None:
            if self.pk and ancestor.pk == self.pk:
                raise ValidationError({
                    "parent": "لا يمكن إنشاء دورة في تسلسل الأقسام."
                })
            ancestor = ancestor.parent

    def __str__(self):
        return self.name




class Product(models.Model):
    name = models.CharField(
        "اسم المنتج",
        max_length=200,
    )
    description = models.TextField(
        "وصف المنتج",
        blank=True,
    )
    category = models.ForeignKey(
        Category,
        verbose_name="القسم",
        on_delete=models.PROTECT,
        related_name="products",
    )
    is_active = models.BooleanField(
        "منشور",
        default=False,
        db_index=True,
    )
    is_featured = models.BooleanField(
        "يظهر في الصفحة الرئيسية",
        default=False,
        db_index=True,
    )
    display_order = models.PositiveIntegerField(
        "ترتيب العرض",
        default=0,
    )
    slug = models.SlugField(
        "الرابط المختصر",
        max_length=220,
        unique=True,
        allow_unicode=True,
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
        verbose_name = "منتج"
        verbose_name_plural = "المنتجات"
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(
                fields=["is_active", "display_order"],
                name="product_active_order_idx",
            ),
            models.Index(
                fields=["is_featured", "is_active"],
                name="product_featured_active_idx",
            ),
            models.Index(
                fields=["category", "is_active"],
                name="product_category_active_idx",
            ),
        ]

    def __str__(self):
        return self.name



class ProductImage(models.Model):
    product = models.ForeignKey(
        Product,
        verbose_name="المنتج",
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(
        "الصورة",
        upload_to="catalog/products/",
        storage=_cloudinary_storage,
        validators=[validate_catalog_image],
    )
    alt_text = models.CharField(
        "النص البديل",
        max_length=255,
        blank=True,
    )
    display_order = models.PositiveIntegerField(
        "ترتيب العرض",
        default=0,
    )

    class Meta:
        verbose_name = "صورة منتج"
        verbose_name_plural = "صور المنتجات"
        ordering = ["display_order", "id"]

    def __str__(self):
        return f"صورة {self.product.name} - {self.pk}"





class ProductVariant(models.Model):
    product = models.ForeignKey(
        Product,
        verbose_name="المنتج",
        on_delete=models.PROTECT,
        related_name="variants",
    )
    option_name = models.CharField(
        "اسم الخيار",
        max_length=100,
    )
    quantity_value = models.DecimalField(
        "الكمية أو الوزن",
        max_digits=10,
        decimal_places=3,
        validators=[MinValueValidator(0.001)],
    )
    unit = models.CharField(
        "وحدة القياس",
        max_length=30,
    )
    sale_price = models.DecimalField(
        "سعر البيع",
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    cost_price = models.DecimalField(
        "تكلفة الشراء",
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    is_available = models.BooleanField(
        "متاح للبيع",
        default=True,
        db_index=True,
    )
    display_order = models.PositiveIntegerField(
        "ترتيب العرض",
        default=0,
    )

    class Meta:
        verbose_name = "خيار بيع"
        verbose_name_plural = "خيارات البيع"
        ordering = ["display_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity_value__gt=0),
                name="variant_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(sale_price__gte=0),
                name="variant_sale_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(cost_price__isnull=True)
                    | models.Q(cost_price__gte=0)
                ),
                name="variant_cost_price_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.product.name} - {self.option_name}"