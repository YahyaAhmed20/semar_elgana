from .models import ReturnRequest


def get_customer_return_requests(*, customer):
    return (
        ReturnRequest.objects
        .filter(customer=customer)
        .select_related("order")
        .prefetch_related("items__order_item")
        .order_by("-created_at", "-pk")
    )


def get_customer_return_request_by_id(*, customer, return_request_id):
    return (
        ReturnRequest.objects
        .filter(customer=customer, pk=return_request_id)
        .select_related("order")
        .prefetch_related("items__order_item")
        .first()
    )


def get_all_return_requests():
    return (
        ReturnRequest.objects
        .select_related("order", "customer")
        .prefetch_related("items__order_item")
        .order_by("-created_at", "-pk")
    )


def get_return_request_by_id(*, return_request_id):
    return (
        ReturnRequest.objects
        .filter(pk=return_request_id)
        .select_related("order", "customer")
        .prefetch_related("items__order_item")
        .first()
    )