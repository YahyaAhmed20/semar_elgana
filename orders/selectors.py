from .models import Order


def get_customer_orders(*, customer):
    return (
        Order.objects
        .filter(customer=customer)
        .prefetch_related(
            "items",
            "status_history",
        )
        .order_by("-created_at", "-id")
    )


def get_all_orders():
    return (
        Order.objects
        .select_related("customer")
        .prefetch_related(
            "items",
            "status_history",
        )
        .order_by("-created_at", "-id")
    )


def get_order_by_id(*, order_id):
    return (
        Order.objects
        .filter(pk=order_id)
        .select_related("customer")
        .prefetch_related(
            "items",
            "status_history__performed_by",
        )
        .first()
    )