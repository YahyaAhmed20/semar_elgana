from django.db.models import Prefetch

from .models import Cart, CartItem


def get_active_cart(*, user):
    """
    Return the customer's active cart with its items
    and related product data loaded efficiently.
    """

    if not user or not user.is_authenticated:
        return None

    items_queryset = (
        CartItem.objects
        .select_related(
            "variant",
            "variant__product",
            "variant__product__category",
            "variant__inventory",

        )
        .order_by("added_at", "id")
    )

    return (
        Cart.objects
        .filter(
            user_id=user.pk,
            status=Cart.Status.ACTIVE,
        )
        .prefetch_related(
            Prefetch(
                "items",
                queryset=items_queryset,
                to_attr="loaded_items",
            )
        )
        .first()
    )