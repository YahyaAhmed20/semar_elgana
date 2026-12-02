from django.db.models import Exists, OuterRef

from expenses.models import Expense
from inventory.models import StockMovement
from orders.models import Order, OrderItem, OrderStatusHistory
from returns.models import Refund, ReturnInspectionItem, ReturnRestockMovement


def delivered_order_items(*, start, end):
    """
    OrderItems belonging to orders that recorded a real DELIVERED transition
    within [start, end).

    Uses an Exists subquery so an order with several matching history rows
    never duplicates its items. The order's current status is irrelevant: an
    order later moved to PARTIALLY_RETURNED or RETURNED still counts as an
    original delivered sale.
    """

    delivered_history = OrderStatusHistory.objects.filter(
        order=OuterRef("order"),
        new_status=Order.Status.DELIVERED,
        created_at__gte=start,
        created_at__lt=end,
    )

    return (
        OrderItem.objects
        .filter(Exists(delivered_history))
        .select_related("order")
        .order_by("id")
    )


def inspected_returns(*, start, end):
    """
    ReturnInspectionItem rows whose inspection actually happened within
    [start, end), based on ReturnInspection.inspected_at (never the request
    creation or approval date). Each inspection item maps to exactly one
    receipt item and one return item, so no join duplication occurs.
    """

    return (
        ReturnInspectionItem.objects
        .filter(
            inspection__inspected_at__gte=start,
            inspection__inspected_at__lt=end,
        )
        .select_related("receipt_item__return_item")
        .order_by("id")
    )


def settled_refunds(*, start, end):
    """
    Refunds actually settled (status SETTLED) within [start, end).

    Refund is created directly in SETTLED state by the Returns service, so
    created_at is the real settlement time (there is no separate settled_at).
    Multiple partial refunds per return request are all included.
    """

    return (
        Refund.objects
        .filter(
            status=Refund.Status.SETTLED,
            created_at__gte=start,
            created_at__lt=end,
        )
        .select_related("return_request")
        .order_by("id")
    )


def restocked_movements(*, start, end):
    """
    ReturnRestockMovement rows whose actual stock movement happened within
    [start, end), based on StockMovement.created_at (never the return request
    or inspection date). Each movement has exactly one stock_movement and one
    inspection item, so no join duplication occurs. The original cost is read
    from the linked OrderItem.cost_price snapshot.
    """

    return (
        ReturnRestockMovement.objects
        .filter(
            stock_movement__created_at__gte=start,
            stock_movement__created_at__lt=end,
            stock_movement__movement_type=StockMovement.MovementType.ADDITION,
        )
        .select_related(
            "stock_movement",
            "inspection_item__receipt_item__return_item__order_item",
        )
        .order_by("id")
    )


def expenses_in_period(*, start, end):
    """
    Expenses whose expense_date falls within [start, end).

    start is inclusive, end is exclusive. Archived expenses are INCLUDED:
    archiving only hides an expense from normal operational listings, it does
    not reverse or exclude the expense from accounting reports. This is a
    standalone queryset so expense rows can never multiply other report totals.
    """

    return (
        Expense.objects
        .filter(expense_date__gte=start, expense_date__lt=end)
        .order_by("id")
    )


def delivered_orders(*, start, end):
    """
    Orders that recorded a real DELIVERED transition within [start, end).

    Uses an Exists subquery so an order with several matching DELIVERED history
    rows is returned exactly once (no fee duplication). The order's current
    status is irrelevant: an order later moved to PARTIALLY_RETURNED or
    RETURNED still counts as delivered in the period. This is a standalone
    queryset over Order, kept separate from the item-level sales query so
    delivery-fee aggregation cannot multiply other report totals.
    """

    delivered_history = OrderStatusHistory.objects.filter(
        order=OuterRef("pk"),
        new_status=Order.Status.DELIVERED,
        created_at__gte=start,
        created_at__lt=end,
    )

    return (
        Order.objects
        .filter(Exists(delivered_history))
        .order_by("id")
    )