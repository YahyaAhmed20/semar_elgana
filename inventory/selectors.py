from decimal import Decimal

from django.db.models import (
    BooleanField,
    Case,
    F,
    Q,
    Value,
    When,
)
from django.db.models.functions import Coalesce

from catalog.models import ProductVariant

from .models import Inventory, StockMovement


def get_inventory_items(*, low_stock_only=False, search=""):
    """
    Return all product variants, including those without inventory records.
    Missing inventory records are treated as zero stock and zero threshold.
    """
    queryset = ProductVariant.objects.select_related(
        "product",
        "product__category",
        "inventory",
    ).annotate(
        stock_quantity=Coalesce(
            "inventory__quantity",
            Value(Decimal("0.000")),
        ),
        reserved_quantity=Coalesce(
            "inventory__reserved_quantity",
            Value(Decimal("0.000")),
        ),
        low_stock_threshold=Coalesce(
            "inventory__low_stock_threshold",
            Value(Decimal("0.000")),
        ),
        stock_updated_at=F("inventory__updated_at"),
    ).annotate(
        available_quantity=F("stock_quantity") - F("reserved_quantity"),
    ).annotate(
        is_low_stock=Case(
            When(
                Q(inventory__isnull=True)
                | Q(available_quantity__lte=F("low_stock_threshold")),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        )
    )

    if low_stock_only:
        queryset = queryset.filter(is_low_stock=True)

    if search:
        search = search.strip()
        queryset = queryset.filter(
            Q(product__name__icontains=search)
            | Q(option_name__icontains=search)
            | Q(product__category__name__icontains=search)
        )

    return queryset.order_by(
        "product__name",
        "display_order",
        "id",
    )


def get_manageable_variants(*, search=""):
    """
    Return all product variants, including unavailable variants.
    """
    queryset = ProductVariant.objects.select_related(
        "product",
        "product__category",
    )

    if search:
        search = search.strip()
        queryset = queryset.filter(
            Q(product__name__icontains=search)
            | Q(option_name__icontains=search)
            | Q(product__category__name__icontains=search)
        )

    return queryset.order_by(
        "product__name",
        "display_order",
        "id",
    )


def get_stock_movements(*, variant_id=None, limit=100):
    queryset = StockMovement.objects.select_related(
        "variant",
        "variant__product",
        "created_by",
    )

    if variant_id is not None:
        queryset = queryset.filter(variant_id=variant_id)

    return queryset.order_by(
        "-created_at",
        "-id",
    )[:limit]


def get_inventory_item_by_variant(*, variant_id):
    return (
        Inventory.objects.select_related(
            "variant",
            "variant__product",
            "variant__product__category",
        )
        .filter(variant_id=variant_id)
        .first()
    )


def get_product_variant_by_id(*, variant_id):
    return (
        ProductVariant.objects.select_related(
            "product",
            "product__category",
        )
        .filter(pk=variant_id)
        .first()
    )