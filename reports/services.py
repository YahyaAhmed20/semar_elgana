from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.utils import timezone

from .selectors import (
    delivered_order_items,
    delivered_orders,
    expenses_in_period,
    inspected_returns,
    restocked_movements,
    settled_refunds,
)


def _to_start(value):
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else timezone.make_aware(value)
    if isinstance(value, date):
        return timezone.make_aware(datetime.combine(value, time.min))
    raise ValueError("Invalid period start.")


def _to_end(value):
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else timezone.make_aware(value)
    if isinstance(value, date):
        return timezone.make_aware(datetime.combine(value, time.min))
    raise ValueError("Invalid period end.")


def sales_report(*, start, end):
    """
    Product sales for delivered orders within [start, end).

    start is inclusive, end is exclusive (after normalization). Sales use
    OrderItem.line_total; delivered order count is the number of distinct
    orders, not the number of order items.
    """

    start_dt = _to_start(start)
    end_dt = _to_end(end)

    items = delivered_order_items(start=start_dt, end=end_dt)

    gross_sales = (
        items.aggregate(total=Sum("line_total"))["total"] or Decimal("0.00")
    )

    delivered_orders = items.values("order_id").distinct().count()

    return {
        "gross_sales": gross_sales,
        "delivered_orders": delivered_orders,
    }


def returns_report(*, start, end):
    """
    Value of goods actually inspected/returned within [start, end).

    returns_value = Σ (inspected_quantity × unit_value_snapshot). The date
    basis is ReturnInspection.inspected_at; multiple valid inspections are
    summed. Quantities already capped by the Returns service (inspected ≤
    received) are never exceeded. Does not use approved_amount or Refund.
    """

    start_dt = _to_start(start)
    end_dt = _to_end(end)

    items = inspected_returns(start=start_dt, end=end_dt)

    aggregate = items.aggregate(
        returns_value=Sum(
            F("inspected_quantity")
            * F("receipt_item__return_item__unit_value_snapshot")
        ),
        inspected_quantity=Sum("inspected_quantity"),
        inspected_items=Count("id"),
    )

    inspections = items.values("inspection_id").distinct().count()

    return {
        "returns_value": aggregate["returns_value"] or Decimal("0.00"),
        "inspected_quantity": (
            aggregate["inspected_quantity"] or Decimal("0.000")
        ),
        "inspected_items": aggregate["inspected_items"] or 0,
        "inspections": inspections,
    }


def refunds_report(*, start, end):
    """
    Independent financial indicator: cash refunds actually settled within
    [start, end). Only SETTLED refunds count; created_at is the settlement
    time. Never subtracted again from net sales or returns value.
    """

    start_dt = _to_start(start)
    end_dt = _to_end(end)

    refunds = settled_refunds(start=start_dt, end=end_dt)

    aggregate = refunds.aggregate(
        total=Sum("amount"),
        count=Count("id"),
    )

    return_requests = refunds.values("return_request_id").distinct().count()

    return {
        "refunds_settled": aggregate["total"] or Decimal("0.00"),
        "settled_refunds_count": aggregate["count"] or 0,
        "return_requests": return_requests,
    }


_CENTS = Decimal("0.01")
_RATIO = Decimal("0.0001")


def cogs_report(*, start, end):
    """
    Cost of goods sold (known part) for [start, end).

    Sales cost = Σ OrderItem.cost_price × quantity for delivered items
    (delivered date from OrderStatusHistory). Restocked cost (deducted) =
    Σ original OrderItem.cost_price × ReturnRestockMovement.quantity, dated by
    StockMovement.created_at. NULL cost_price is never treated as zero: such
    lines are counted as missing and the result is flagged incomplete.

    Coverage is line-based (items with cost ÷ total items), never a summed
    quantity across different units. Sales and restock are aggregated
    separately to avoid join multiplication.
    """

    start_dt = _to_start(start)
    end_dt = _to_end(end)

    sold_items = list(delivered_order_items(start=start_dt, end=end_dt))
    sold_items_total = len(sold_items)
    sold_items_with_cost = 0
    cogs_sold_known = Decimal("0.00")
    for item in sold_items:
        if item.cost_price is not None:
            sold_items_with_cost += 1
            cogs_sold_known += item.cost_price * item.quantity
    sold_items_missing = sold_items_total - sold_items_with_cost
    sold_coverage_ratio = (
        Decimal(sold_items_with_cost) / Decimal(sold_items_total)
        if sold_items_total
        else Decimal("0")
    )

    movements = list(restocked_movements(start=start_dt, end=end_dt))
    restock_movements_total = len(movements)
    restock_movements_with_cost = 0
    restocked_cost_known = Decimal("0.00")
    item_cost = {}
    for movement in movements:
        order_item = movement.inspection_item.receipt_item.return_item.order_item
        cost = order_item.cost_price
        item_cost[order_item.id] = cost
        if cost is not None:
            restock_movements_with_cost += 1
            restocked_cost_known += cost * movement.quantity
    restock_movements_missing = restock_movements_total - restock_movements_with_cost

    restocked_items_total = len(item_cost)
    restocked_items_with_cost = sum(
        1 for cost in item_cost.values() if cost is not None
    )
    restocked_items_missing = restocked_items_total - restocked_items_with_cost
    restocked_coverage_ratio = (
        Decimal(restocked_items_with_cost) / Decimal(restocked_items_total)
        if restocked_items_total
        else Decimal("0")
    )

    net_cogs_known = cogs_sold_known - restocked_cost_known
    cost_complete = (
        sold_items_missing == 0 and restocked_items_missing == 0
    )

    return {
        "cogs_sold_known": cogs_sold_known.quantize(_CENTS),
        "sold_items_total": sold_items_total,
        "sold_items_with_cost": sold_items_with_cost,
        "sold_items_missing": sold_items_missing,
        "sold_coverage_ratio": sold_coverage_ratio.quantize(_RATIO),
        "restocked_cost_known": restocked_cost_known.quantize(_CENTS),
        "restock_movements_total": restock_movements_total,
        "restock_movements_with_cost": restock_movements_with_cost,
        "restock_movements_missing": restock_movements_missing,
        "restocked_items_total": restocked_items_total,
        "restocked_items_with_cost": restocked_items_with_cost,
        "restocked_items_missing": restocked_items_missing,
        "restocked_coverage_ratio": restocked_coverage_ratio.quantize(_RATIO),
        "net_cogs_known": net_cogs_known.quantize(_CENTS),
        "cost_complete": cost_complete,
    }


def expenses_report(*, start, end):
    """
    Total expenses within [start, end) based on expense_date.

    start is inclusive, end is exclusive (after normalization). Archived
    expenses are included: archiving hides an expense from operational
    listings but does not reverse or exclude it from accounting. The amount
    is summed from Expense.amount with Decimal precision preserved. This is an
    independent aggregation over its own queryset, so it cannot multiply the
    totals of the sales, returns, refunds, or COGS reports.
    """

    start_date = _to_start(start).date()
    end_date = _to_end(end).date()

    expenses = expenses_in_period(start=start_date, end=end_date)

    aggregate = expenses.aggregate(
        total=Sum("amount"),
        count=Count("id"),
    )

    return {
        "total_expenses": aggregate["total"] or Decimal("0.00"),
        "expenses_count": aggregate["count"] or 0,
    }


def delivery_fees_report(*, start, end):
    """
    Delivery fees for orders actually delivered within [start, end).

    The date basis is the OrderStatusHistory transition to DELIVERED; orders
    never delivered in the period are excluded. Fees are a SEPARATE metric:
    they are not subtracted from sales, returns, refunds, COGS, or expenses,
    and are excluded from estimated profit until delivery-cost treatment is
    decided. An Exists-based Order queryset guarantees each order is counted
    once, so multiple DELIVERED history rows cannot duplicate fees, and the
    independent aggregation cannot multiply other report totals. Decimal
    precision is preserved; an empty period yields Decimal("0.00").

    ``delivered_orders`` counts only delivered orders that ACTUALLY carry a
    delivery fee (> 0), i.e. the same condition as the fee sum. A delivered
    order with a zero fee contributes nothing to either figure.
    """

    start_dt = _to_start(start)
    end_dt = _to_end(end)

    orders = delivered_orders(start=start_dt, end=end_dt).filter(
        delivery_fee__gt=0
    )

    aggregate = orders.aggregate(
        total=Sum("delivery_fee"),
        count=Count("id"),
    )

    return {
        "delivery_fees": aggregate["total"] or Decimal("0.00"),
        "delivered_orders": aggregate["count"] or 0,
    }


def profit_report(*, start, end, sales=None, returns=None, cogs=None, expenses=None):
    """
    Estimated profit for [start, end).

    estimated_profit = net_sales − net_cogs_known − total_expenses, where
    net_sales = gross_sales − returns_value. Delivery fees are EXCLUDED from
    profit until delivery-cost treatment is explicitly decided; they are only
    reported separately by delivery_fees_report. Reuses the existing report
    services so there is a single source of truth for each component.

    The sales/returns/cogs/expenses components may be supplied by the caller
    (e.g. build_financial_report) to avoid recomputing them; when omitted they
    are computed here so direct callers keep working unchanged.
    """

    sales = sales_report(start=start, end=end) if sales is None else sales
    returns = (
        returns_report(start=start, end=end) if returns is None else returns
    )
    cogs = cogs_report(start=start, end=end) if cogs is None else cogs
    expenses = (
        expenses_report(start=start, end=end) if expenses is None else expenses
    )

    net_sales = sales["gross_sales"] - returns["returns_value"]
    estimated_profit = (
        net_sales - cogs["net_cogs_known"] - expenses["total_expenses"]
    )

    return {
        "gross_sales": sales["gross_sales"],
        "returns_value": returns["returns_value"],
        "net_sales": net_sales,
        "net_cogs_known": cogs["net_cogs_known"],
        "total_expenses": expenses["total_expenses"],
        "estimated_profit": estimated_profit,
        "delivery_fees_excluded": True,
    }


def build_financial_report(*, start, end):
    """
    Compute every report component exactly once for [start, end).

    Returns the same keys the dashboard template and consumers expect
    ("sales", "returns", "refunds", "cogs", "expenses", "delivery_fees",
    "profit"). profit_report receives the already-computed components so the
    sales/returns/cogs/expenses queries are not repeated. Accounting rules and
    the separation of delivery fees from profit are unchanged.
    """

    sales = sales_report(start=start, end=end)
    returns = returns_report(start=start, end=end)
    refunds = refunds_report(start=start, end=end)
    cogs = cogs_report(start=start, end=end)
    expenses = expenses_report(start=start, end=end)
    delivery_fees = delivery_fees_report(start=start, end=end)
    profit = profit_report(
        start=start,
        end=end,
        sales=sales,
        returns=returns,
        cogs=cogs,
        expenses=expenses,
    )

    return {
        "sales": sales,
        "returns": returns,
        "refunds": refunds,
        "cogs": cogs,
        "expenses": expenses,
        "delivery_fees": delivery_fees,
        "profit": profit,
    }