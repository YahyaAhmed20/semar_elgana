from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from unittest import mock

from accounts.models import UserRole
from catalog.models import Category, Product, ProductVariant
from delivery.models import DeliveryZone
from expenses.models import Expense
from inventory.models import StockMovement
from orders.models import Order, OrderItem, OrderStatusHistory
from orders.services import transition_order_status
from returns.models import (
    Refund,
    ReturnInspection,
    ReturnInspectionItem,
    ReturnRequest,
    ReturnRestockMovement,
)
from returns.services import (
    apply_restock,
    create_return_request,
    receive_return_items,
    record_inspection,
    review_return_request,
    settle_refund,
)

from .services import (
    build_financial_report,
    cogs_report,
    delivery_fees_report,
    expenses_report,
    profit_report,
    refunds_report,
    returns_report,
    sales_report,
)
from . import services as reports_services

User = get_user_model()


class SalesReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="reports-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="reports-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Reports Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )

    def _order(self, *, status, line_total="100.00"):
        order = Order.objects.create(
            order_number=f"REP-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal(line_total),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(line_total),
            status=status,
        )
        OrderItem.objects.create(
            order=order,
            product_name="منتج",
            option_name="1kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            unit_price=Decimal(line_total),
            quantity=Decimal("1"),
            discount_amount=Decimal("0.00"),
            line_total=Decimal(line_total),
        )
        return order

    _counter = 0

    def _seq(self):
        SalesReportTests._counter += 1
        return SalesReportTests._counter

    def _deliver(self, order, *, at):
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(pk=history.pk).update(created_at=at)
        return history

    def test_delivered_in_period_counted(self):
        order = self._order(status=Order.Status.DELIVERED)
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = sales_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("100.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_non_delivered_not_counted(self):
        self._order(status=Order.Status.PENDING)

        report = sales_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)

    def test_delivered_then_returned_still_counted(self):
        order = self._order(status=Order.Status.DELIVERED)
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )
        Order.objects.filter(pk=order.pk).update(
            status=Order.Status.RETURNED
        )

        report = sales_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("100.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_multiple_matching_history_no_duplication(self):
        order = self._order(status=Order.Status.DELIVERED)
        at = timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        self._deliver(order, at=at)
        self._deliver(order, at=at)

        report = sales_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("100.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_period_boundaries(self):
        start_order = self._order(status=Order.Status.DELIVERED)
        self._deliver(
            start_order,
            at=timezone.make_aware(datetime(2026, 1, 1, 0, 0)),
        )
        end_order = self._order(status=Order.Status.DELIVERED)
        self._deliver(
            end_order,
            at=timezone.make_aware(datetime(2026, 2, 1, 0, 0)),
        )

        report = sales_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("100.00"))
        self.assertEqual(report["delivered_orders"], 1)


class ReturnsReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ret-rep-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="ret-rep-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="ret-rep-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Ret Rep Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Ret Rep Cat",
            slug="ret-rep-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Ret Rep Product",
            slug="ret-rep-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    _counter = 0

    def _seq(self):
        ReturnsReportTests._counter += 1
        return ReturnsReportTests._counter

    def _delivered_order(self, *, quantity=10, unit_price="100.00"):
        order = Order.objects.create(
            order_number=f"RETREP-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal(unit_price) * Decimal(quantity),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(unit_price) * Decimal(quantity),
            status=Order.Status.DELIVERED,
        )
        item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(quantity),
            unit_price=Decimal(unit_price),
            line_total=Decimal(unit_price) * Decimal(quantity),
        )
        return order, item

    def _request(self, order, item, quantity=10):
        return create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": item.pk, "quantity": quantity}],
        )

    def _approve(self, request, quantity=10):
        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": request.items.first().pk,
                "approved_quantity": quantity,
            }],
        )
        request.refresh_from_db()

    def _receive(self, request, quantity=10):
        return receive_return_items(
            receiver=self.staff,
            return_request_id=request.pk,
            items=[{
                "return_item_id": request.items.first().pk,
                "quantity": quantity,
            }],
        )

    def _inspect(self, receipt, quantity, *, at):
        inspection = record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt.items.first().pk,
                "inspected_quantity": quantity,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )
        ReturnInspection.objects.filter(pk=inspection.pk).update(
            inspected_at=at
        )
        return inspection

    def test_inspected_in_period_counted(self):
        order, item = self._delivered_order()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        self._inspect(
            receipt,
            10,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["returns_value"], Decimal("1000.00"))
        self.assertEqual(report["inspected_quantity"], Decimal("10.000"))
        self.assertEqual(report["inspections"], 1)

    def test_not_inspected_not_counted(self):
        order, item = self._delivered_order()
        request = self._request(order, item)
        self._approve(request)
        self._receive(request)

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["returns_value"], Decimal("0.00"))
        self.assertEqual(report["inspections"], 0)

    def test_multiple_inspections_summed(self):
        order, item = self._delivered_order()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        self._inspect(
            receipt,
            4,
            at=timezone.make_aware(datetime(2026, 1, 5, 12, 0)),
        )
        self._inspect(
            receipt,
            6,
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["returns_value"], Decimal("1000.00"))
        self.assertEqual(report["inspected_quantity"], Decimal("10.000"))
        self.assertEqual(report["inspections"], 2)

    def test_uses_snapshot_not_current_price(self):
        order, item = self._delivered_order()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        ProductVariant.objects.filter(pk=self.variant.pk).update(
            sale_price="999.00"
        )
        self._inspect(
            receipt,
            10,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["returns_value"], Decimal("1000.00"))

    def test_end_boundary_exclusive(self):
        order, item = self._delivered_order()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        self._inspect(
            receipt,
            10,
            at=timezone.make_aware(datetime(2026, 2, 1, 0, 0)),
        )

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["returns_value"], Decimal("0.00"))
        self.assertEqual(report["inspections"], 0)

    def test_cannot_exceed_received_quantity(self):
        order, item = self._delivered_order(quantity=10)
        request = self._request(order, item, quantity=10)
        self._approve(request, quantity=10)
        receipt = self._receive(request, quantity=10)

        with self.assertRaises(ValidationError):
            record_inspection(
                inspector=self.staff,
                receipt_id=receipt.pk,
                items=[{
                    "receipt_item_id": receipt.items.first().pk,
                    "inspected_quantity": 11,
                    "damaged_quantity": 0,
                    "restock_eligible_quantity": 0,
                }],
            )

        report = returns_report(start=date(2026, 1, 1), end=date(2026, 2, 1))
        self.assertEqual(report["returns_value"], Decimal("0.00"))


class RefundReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ref-rep-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="ref-rep-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="ref-rep-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Ref Rep Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Ref Rep Cat",
            slug="ref-rep-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Ref Rep Product",
            slug="ref-rep-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    _counter = 0

    def _seq(self):
        RefundReportTests._counter += 1
        return RefundReportTests._counter

    def _approved_request(self, *, approved_amount="100.00"):
        order = Order.objects.create(
            order_number=f"REFREP-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal("1000.00"),
            discount_total=Decimal("0.00"),
            grand_total=Decimal("1000.00"),
            status=Order.Status.DELIVERED,
        )
        item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal("10"),
            unit_price=Decimal("100.00"),
            line_total=Decimal("1000.00"),
        )
        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": item.pk, "quantity": 10}],
        )
        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": request.items.first().pk,
                "approved_quantity": 10,
            }],
        )
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal(approved_amount)
        )
        request.refresh_from_db()
        return request

    def _settle(self, request, amount, *, at):
        refund = settle_refund(
            actor=self.owner,
            return_request_id=request.pk,
            amount=amount,
        )
        Refund.objects.filter(pk=refund.pk).update(created_at=at)
        return refund

    def test_settled_counted(self):
        request = self._approved_request()
        self._settle(
            request,
            "100.00",
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = refunds_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["refunds_settled"], Decimal("100.00"))
        self.assertEqual(report["settled_refunds_count"], 1)
        self.assertEqual(report["return_requests"], 1)

    def test_pending_not_counted(self):
        request = self._approved_request()
        Refund.objects.create(
            return_request=request,
            amount=Decimal("50.00"),
            status=Refund.Status.PENDING,
            performed_by=self.owner,
        )

        report = refunds_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["refunds_settled"], Decimal("0.00"))
        self.assertEqual(report["settled_refunds_count"], 0)

    def test_multiple_settled_summed(self):
        request = self._approved_request(approved_amount="100.00")
        self._settle(
            request,
            "40.00",
            at=timezone.make_aware(datetime(2026, 1, 5, 12, 0)),
        )
        self._settle(
            request,
            "60.00",
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )

        report = refunds_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["refunds_settled"], Decimal("100.00"))
        self.assertEqual(report["settled_refunds_count"], 2)
        self.assertEqual(report["return_requests"], 1)

    def test_end_boundary_exclusive(self):
        request = self._approved_request()
        self._settle(
            request,
            "100.00",
            at=timezone.make_aware(datetime(2026, 2, 1, 0, 0)),
        )

        report = refunds_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["refunds_settled"], Decimal("0.00"))
        self.assertEqual(report["settled_refunds_count"], 0)

    def test_non_settled_do_not_affect_total(self):
        request = self._approved_request()
        Refund.objects.create(
            return_request=request,
            amount=Decimal("30.00"),
            status=Refund.Status.PENDING,
            performed_by=self.owner,
        )
        self._settle(
            request,
            "70.00",
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = refunds_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["refunds_settled"], Decimal("70.00"))
        self.assertEqual(report["settled_refunds_count"], 1)


class COGSReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="cogs-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="cogs-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="cogs-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Cogs Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Cogs Cat",
            slug="cogs-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Cogs Product",
            slug="cogs-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    _counter = 0

    def _seq(self):
        COGSReportTests._counter += 1
        return COGSReportTests._counter

    def _delivered_item(
        self,
        *,
        cost_price="70.00",
        quantity=10,
        unit="kg",
        quantity_value="1.000",
        unit_price="100.00",
        delivered_at=None,
    ):
        order = Order.objects.create(
            order_number=f"COGS-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal(unit_price) * Decimal(quantity),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(unit_price) * Decimal(quantity),
            status=Order.Status.DELIVERED,
        )
        item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=Decimal(quantity_value),
            variant=self.variant,
            unit=unit,
            quantity=Decimal(quantity),
            unit_price=Decimal(unit_price),
            cost_price=(
                Decimal(cost_price) if cost_price is not None else None
            ),
            line_total=Decimal(unit_price) * Decimal(quantity),
        )
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        at = delivered_at or timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        OrderStatusHistory.objects.filter(pk=history.pk).update(created_at=at)
        return order, item

    def _request(self, order, item, quantity=10):
        return create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": item.pk, "quantity": quantity}],
        )

    def _approve(self, request, quantity=10):
        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": request.items.first().pk,
                "approved_quantity": quantity,
            }],
        )

    def _receive(self, request, quantity=10):
        return receive_return_items(
            receiver=self.staff,
            return_request_id=request.pk,
            items=[{
                "return_item_id": request.items.first().pk,
                "quantity": quantity,
            }],
        )

    def _inspect(self, receipt, *, inspected=10, restock=10):
        inspection = record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt.items.first().pk,
                "inspected_quantity": inspected,
                "damaged_quantity": 0,
                "restock_eligible_quantity": restock,
            }],
        )
        return ReturnInspectionItem.objects.get(inspection=inspection)

    def _restock(self, inspection_item, *, at):
        apply_restock(
            actor=self.owner,
            inspection_item_ids=[inspection_item.pk],
        )
        movement = ReturnRestockMovement.objects.filter(
            inspection_item=inspection_item
        ).latest("id")
        StockMovement.objects.filter(pk=movement.stock_movement_id).update(
            created_at=at
        )
        return movement

    def test_delivered_cost_from_snapshot(self):
        self._delivered_item(cost_price="70.00", quantity=10)

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["cogs_sold_known"], Decimal("700.00"))
        self.assertEqual(report["sold_items_total"], 1)
        self.assertEqual(report["sold_items_with_cost"], 1)
        self.assertEqual(report["sold_items_missing"], 0)
        self.assertTrue(report["cost_complete"])

    def test_null_cost_is_incomplete_not_zero(self):
        self._delivered_item(cost_price=None, quantity=10)

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["cogs_sold_known"], Decimal("0.00"))
        self.assertEqual(report["sold_items_with_cost"], 0)
        self.assertEqual(report["sold_items_missing"], 1)
        self.assertEqual(report["sold_coverage_ratio"], Decimal("0.0000"))
        self.assertFalse(report["cost_complete"])

    def test_no_restock_before_actual_restock(self):
        order, item = self._delivered_item()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        self._inspect(receipt, inspected=10, restock=10)

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_items_total"], 0)
        self.assertEqual(report["net_cogs_known"], Decimal("700.00"))

    def test_restock_deducted_by_stock_movement_date(self):
        order, item = self._delivered_item()
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection_item = self._inspect(receipt, inspected=10, restock=10)
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_cost_known"], Decimal("700.00"))
        self.assertEqual(report["restocked_items_total"], 1)
        self.assertEqual(report["net_cogs_known"], Decimal("0.00"))

    def test_delivery_and_return_in_later_period(self):
        order, item = self._delivered_item(
            delivered_at=timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        )
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection_item = self._inspect(receipt, inspected=10, restock=10)
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 2, 10, 12, 0)),
        )

        jan = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))
        feb = cogs_report(start=date(2026, 2, 1), end=date(2026, 3, 1))

        self.assertEqual(jan["cogs_sold_known"], Decimal("700.00"))
        self.assertEqual(jan["restocked_items_total"], 0)
        self.assertEqual(jan["net_cogs_known"], Decimal("700.00"))
        self.assertEqual(feb["cogs_sold_known"], Decimal("0.00"))
        self.assertEqual(feb["restocked_cost_known"], Decimal("700.00"))
        self.assertEqual(feb["net_cogs_known"], Decimal("-700.00"))

    def test_multiple_delivered_history_no_duplication(self):
        order, item = self._delivered_item()
        at = timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.DELIVERED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(
            order=order, new_status=Order.Status.DELIVERED
        ).update(created_at=at)

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["sold_items_total"], 1)
        self.assertEqual(report["cogs_sold_known"], Decimal("700.00"))

    def test_multiple_restock_movements_summed_once(self):
        order1, item1 = self._delivered_item()
        request1 = self._request(order1, item1)
        self._approve(request1)
        receipt1 = self._receive(request1)
        inspection_item1 = self._inspect(receipt1, inspected=10, restock=10)

        order2, item2 = self._delivered_item()
        request2 = self._request(order2, item2)
        self._approve(request2)
        receipt2 = self._receive(request2)
        inspection_item2 = self._inspect(receipt2, inspected=10, restock=10)

        self._restock(
            inspection_item1,
            at=timezone.make_aware(datetime(2026, 1, 15, 12, 0)),
        )
        self._restock(
            inspection_item2,
            at=timezone.make_aware(datetime(2026, 1, 25, 12, 0)),
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_items_total"], 2)
        self.assertEqual(report["restocked_cost_known"], Decimal("1400.00"))
        self.assertEqual(report["cogs_sold_known"], Decimal("1400.00"))
        self.assertEqual(report["net_cogs_known"], Decimal("0.00"))

    def test_line_based_coverage_mixed_units(self):
        self._delivered_item(cost_price="70.00", quantity=2, unit="kg")
        self._delivered_item(
            cost_price=None, quantity=3, unit="piece", quantity_value="1.000"
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["sold_items_total"], 2)
        self.assertEqual(report["sold_items_with_cost"], 1)
        self.assertEqual(report["sold_items_missing"], 1)
        self.assertEqual(report["sold_coverage_ratio"], Decimal("0.5000"))
        self.assertFalse(report["cost_complete"])

    def test_period_boundaries(self):
        self._delivered_item(
            delivered_at=timezone.make_aware(datetime(2026, 1, 1, 0, 0))
        )
        self._delivered_item(
            delivered_at=timezone.make_aware(datetime(2026, 2, 1, 0, 0))
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["sold_items_total"], 1)
        self.assertEqual(report["cogs_sold_known"], Decimal("700.00"))

    def test_no_data(self):
        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["cogs_sold_known"], Decimal("0.00"))
        self.assertEqual(report["sold_coverage_ratio"], Decimal("0.0000"))
        self.assertEqual(report["net_cogs_known"], Decimal("0.00"))
        self.assertTrue(report["cost_complete"])

    def test_sales_cost_uses_snapshot_after_variant_change(self):
        self._delivered_item(cost_price="70.00", quantity=10)
        ProductVariant.objects.filter(pk=self.variant.pk).update(
            cost_price="999.00"
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["cogs_sold_known"], Decimal("700.00"))

    def test_restock_cost_uses_snapshot_after_variant_change(self):
        order, item = self._delivered_item(cost_price="70.00")
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection_item = self._inspect(receipt, inspected=10, restock=10)
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )
        ProductVariant.objects.filter(pk=self.variant.pk).update(
            cost_price="999.00"
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_cost_known"], Decimal("700.00"))

    def test_null_restock_cost_is_missing(self):
        order, item = self._delivered_item(cost_price=None)
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection_item = self._inspect(receipt, inspected=10, restock=10)
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_items_total"], 1)
        self.assertEqual(report["restocked_items_with_cost"], 0)
        self.assertEqual(report["restocked_items_missing"], 1)
        self.assertEqual(report["restocked_cost_known"], Decimal("0.00"))
        self.assertFalse(report["cost_complete"])

    def test_restock_period_boundaries(self):
        order1, item1 = self._delivered_item()
        request1 = self._request(order1, item1)
        self._approve(request1)
        receipt1 = self._receive(request1)
        inspection_item1 = self._inspect(receipt1, inspected=10, restock=10)
        self._restock(
            inspection_item1,
            at=timezone.make_aware(datetime(2026, 1, 1, 0, 0)),
        )

        order2, item2 = self._delivered_item()
        request2 = self._request(order2, item2)
        self._approve(request2)
        receipt2 = self._receive(request2)
        inspection_item2 = self._inspect(receipt2, inspected=10, restock=10)
        self._restock(
            inspection_item2,
            at=timezone.make_aware(datetime(2026, 2, 1, 0, 0)),
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restocked_items_total"], 1)
        self.assertEqual(report["restocked_cost_known"], Decimal("700.00"))

    def test_same_item_multiple_movements_coverage_once(self):
        order, item = self._delivered_item(cost_price="70.00", quantity=10)
        request = self._request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection_item = self._inspect(receipt, inspected=10, restock=10)
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 1, 15, 12, 0)),
        )

        second = StockMovement.objects.create(
            variant=self.variant,
            movement_type=StockMovement.MovementType.ADDITION,
            quantity_before=Decimal("0"),
            quantity_after=Decimal("5"),
            reason="manual",
            reference="manual-restock",
        )
        ReturnRestockMovement.objects.create(
            inspection_item=inspection_item,
            stock_movement=second,
            quantity=Decimal("5"),
        )
        StockMovement.objects.filter(pk=second.pk).update(
            created_at=timezone.make_aware(datetime(2026, 1, 25, 12, 0))
        )

        report = cogs_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["restock_movements_total"], 2)
        self.assertEqual(report["restock_movements_with_cost"], 2)
        self.assertEqual(report["restocked_items_total"], 1)
        self.assertEqual(report["restocked_items_with_cost"], 1)
        self.assertEqual(report["restocked_items_missing"], 0)
        self.assertEqual(
            report["restocked_coverage_ratio"],
            Decimal("1.0000"),
        )
        self.assertEqual(report["restocked_cost_known"], Decimal("1050.00"))
        self.assertEqual(report["net_cogs_known"], Decimal("-350.00"))


class ExpensesReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="exp-rep-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

    _counter = 0

    def _seq(self):
        ExpensesReportTests._counter += 1
        return ExpensesReportTests._counter

    def _expense(
        self,
        *,
        amount="100.00",
        expense_date=date(2026, 1, 10),
        is_archived=False,
    ):
        return Expense.objects.create(
            category="إيجار",
            description=f"مصروف {self._seq()}",
            amount=Decimal(amount),
            expense_date=expense_date,
            created_by=self.owner,
            is_archived=is_archived,
        )

    def test_expenses_inside_period_counted(self):
        self._expense(amount="100.00", expense_date=date(2026, 1, 10))
        self._expense(amount="50.00", expense_date=date(2026, 1, 20))

        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("150.00"))
        self.assertEqual(report["expenses_count"], 2)

    def test_expenses_outside_period_excluded(self):
        self._expense(amount="100.00", expense_date=date(2025, 12, 31))
        self._expense(amount="70.00", expense_date=date(2026, 2, 5))

        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("0.00"))
        self.assertEqual(report["expenses_count"], 0)

    def test_archived_expenses_included(self):
        self._expense(amount="100.00", is_archived=False)
        self._expense(amount="40.00", is_archived=True)

        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("140.00"))
        self.assertEqual(report["expenses_count"], 2)

    def test_start_boundary_inclusive(self):
        self._expense(amount="100.00", expense_date=date(2026, 1, 1))

        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("100.00"))
        self.assertEqual(report["expenses_count"], 1)

    def test_end_boundary_exclusive(self):
        self._expense(amount="100.00", expense_date=date(2026, 2, 1))

        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("0.00"))
        self.assertEqual(report["expenses_count"], 0)

    def test_empty_period_returns_decimal_zero(self):
        report = expenses_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["total_expenses"], Decimal("0.00"))
        self.assertEqual(report["expenses_count"], 0)


class DeliveryFeesReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="del-rep-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="del-rep-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Del Rep Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )

    _counter = 0

    def _seq(self):
        DeliveryFeesReportTests._counter += 1
        return DeliveryFeesReportTests._counter

    def _order(self, *, status, delivery_fee="25.00", line_total="100.00"):
        order = Order.objects.create(
            order_number=f"DELREP-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal(delivery_fee),
            subtotal=Decimal(line_total),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(line_total) + Decimal(delivery_fee),
            status=status,
        )
        OrderItem.objects.create(
            order=order,
            product_name="منتج",
            option_name="1kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            unit_price=Decimal(line_total),
            quantity=Decimal("1"),
            discount_amount=Decimal("0.00"),
            line_total=Decimal(line_total),
        )
        return order

    def _deliver(self, order, *, at):
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(pk=history.pk).update(created_at=at)
        return history

    def test_delivered_orders_with_fees_counted(self):
        order = self._order(status=Order.Status.DELIVERED, delivery_fee="25.00")
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("25.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_zero_fee_delivered_not_counted(self):
        order = self._order(
            status=Order.Status.DELIVERED, delivery_fee="0.00"
        )
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)

    def test_not_delivered_excluded(self):
        self._order(status=Order.Status.PENDING, delivery_fee="25.00")

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)

    def test_delivery_outside_period_excluded(self):
        order = self._order(status=Order.Status.DELIVERED, delivery_fee="25.00")
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 2, 10, 12, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)

    def test_start_boundary_inclusive(self):
        order = self._order(status=Order.Status.DELIVERED, delivery_fee="25.00")
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 1, 1, 0, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("25.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_end_boundary_exclusive(self):
        order = self._order(status=Order.Status.DELIVERED, delivery_fee="25.00")
        self._deliver(
            order,
            at=timezone.make_aware(datetime(2026, 2, 1, 0, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)

    def test_multiple_delivered_history_no_duplicate_fees(self):
        order = self._order(status=Order.Status.DELIVERED, delivery_fee="25.00")
        at = timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        self._deliver(order, at=at)
        self._deliver(order, at=at)

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("25.00"))
        self.assertEqual(report["delivered_orders"], 1)

    def test_decimal_precision_and_multiple_orders(self):
        order1 = self._order(
            status=Order.Status.DELIVERED, delivery_fee="25.50"
        )
        self._deliver(
            order1,
            at=timezone.make_aware(datetime(2026, 1, 5, 12, 0)),
        )
        order2 = self._order(
            status=Order.Status.DELIVERED, delivery_fee="10.25"
        )
        self._deliver(
            order2,
            at=timezone.make_aware(datetime(2026, 1, 20, 12, 0)),
        )

        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("35.75"))
        self.assertEqual(report["delivered_orders"], 2)

    def test_empty_period_returns_decimal_zero(self):
        report = delivery_fees_report(
            start=date(2026, 1, 1), end=date(2026, 2, 1)
        )

        self.assertEqual(report["delivery_fees"], Decimal("0.00"))
        self.assertEqual(report["delivered_orders"], 0)


class ProfitReportTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="profit-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="profit-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Profit Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Profit Cat",
            slug="profit-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Profit Product",
            slug="profit-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _delivered_order(self, *, delivery_fee="25.00"):
        order = Order.objects.create(
            order_number="PROFIT-1",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal(delivery_fee),
            subtotal=Decimal("100.00"),
            discount_total=Decimal("0.00"),
            grand_total=Decimal("100.00") + Decimal(delivery_fee),
            status=Order.Status.DELIVERED,
        )
        OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal("1"),
            unit_price=Decimal("100.00"),
            cost_price=Decimal("70.00"),
            line_total=Decimal("100.00"),
        )
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(pk=history.pk).update(
            created_at=timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        )
        return order

    def test_profit_excludes_delivery_fees(self):
        self._delivered_order(delivery_fee="25.00")
        Expense.objects.create(
            category="إيجار",
            description="مصروف",
            amount=Decimal("20.00"),
            expense_date=date(2026, 1, 15),
            created_by=self.owner,
        )

        report = profit_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["gross_sales"], Decimal("100.00"))
        self.assertEqual(report["net_sales"], Decimal("100.00"))
        self.assertEqual(report["net_cogs_known"], Decimal("70.00"))
        self.assertEqual(report["total_expenses"], Decimal("20.00"))
        self.assertEqual(report["estimated_profit"], Decimal("10.00"))
        self.assertTrue(report["delivery_fees_excluded"])

    def test_empty_period_zero_profit(self):
        report = profit_report(start=date(2026, 1, 1), end=date(2026, 2, 1))

        self.assertEqual(report["estimated_profit"], Decimal("0.00"))


class EventDateBasisTests(TestCase):
    """Each metric must land in the period of its own event date.

    A sale delivered in one month and a return inspected in a later month must
    each appear in their correct period, and the earlier period's sales must
    never be rewritten by the later return.
    """

    def setUp(self):
        self.owner = User.objects.create_user(
            email="event-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="event-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="event-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Event Zone",
            delivery_fee="0.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Event Cat",
            slug="event-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Event Product",
            slug="event-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    _counter = 0

    def _seq(self):
        EventDateBasisTests._counter += 1
        return EventDateBasisTests._counter

    def _delivered_order(
        self,
        *,
        delivered_at,
        quantity=10,
        unit_price="100.00",
        delivery_fee="25.00",
    ):
        order = Order.objects.create(
            order_number=f"EVENT-{self._seq()}",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal(delivery_fee),
            subtotal=Decimal(unit_price) * Decimal(quantity),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(unit_price) * Decimal(quantity)
            + Decimal(delivery_fee),
            status=Order.Status.DELIVERED,
        )
        item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(quantity),
            unit_price=Decimal(unit_price),
            cost_price=Decimal("70.00"),
            line_total=Decimal(unit_price) * Decimal(quantity),
        )
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(pk=history.pk).update(
            created_at=delivered_at
        )
        return order, item

    def _inspect(self, order, item, *, inspected_at, quantity=10, restock=0):
        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": item.pk, "quantity": quantity}],
        )
        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": request.items.first().pk,
                "approved_quantity": quantity,
            }],
        )
        receipt = receive_return_items(
            receiver=self.staff,
            return_request_id=request.pk,
            items=[{
                "return_item_id": request.items.first().pk,
                "quantity": quantity,
            }],
        )
        inspection = record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt.items.first().pk,
                "inspected_quantity": quantity,
                "damaged_quantity": 0,
                "restock_eligible_quantity": restock,
            }],
        )
        ReturnInspection.objects.filter(pk=inspection.pk).update(
            inspected_at=inspected_at
        )
        inspection_item = ReturnInspectionItem.objects.get(
            inspection=inspection
        )
        return request, inspection_item

    def _restock(self, inspection_item, *, at):
        apply_restock(
            actor=self.owner,
            inspection_item_ids=[inspection_item.pk],
        )
        movement = ReturnRestockMovement.objects.filter(
            inspection_item=inspection_item
        ).latest("id")
        StockMovement.objects.filter(pk=movement.stock_movement_id).update(
            created_at=at
        )
        return movement

    def _settle(self, request, amount, *, at):
        refund = settle_refund(
            actor=self.owner,
            return_request_id=request.pk,
            amount=amount,
        )
        Refund.objects.filter(pk=refund.pk).update(created_at=at)
        return refund

    JAN = (date(2026, 1, 1), date(2026, 2, 1))
    FEB = (date(2026, 2, 1), date(2026, 3, 1))

    def test_sale_and_return_land_in_their_own_periods(self):
        order, item = self._delivered_order(
            delivered_at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
            quantity=10,
            unit_price="100.00",
            delivery_fee="25.00",
        )
        self._inspect(
            order,
            item,
            inspected_at=timezone.make_aware(datetime(2026, 2, 10, 12, 0)),
            quantity=10,
            restock=0,
        )

        jan_sales = sales_report(start=self.JAN[0], end=self.JAN[1])
        feb_sales = sales_report(start=self.FEB[0], end=self.FEB[1])
        self.assertEqual(jan_sales["gross_sales"], Decimal("1000.00"))
        self.assertEqual(jan_sales["delivered_orders"], 1)
        self.assertEqual(feb_sales["gross_sales"], Decimal("0.00"))
        self.assertEqual(feb_sales["delivered_orders"], 0)

        jan_returns = returns_report(start=self.JAN[0], end=self.JAN[1])
        feb_returns = returns_report(start=self.FEB[0], end=self.FEB[1])
        self.assertEqual(jan_returns["returns_value"], Decimal("0.00"))
        self.assertEqual(feb_returns["returns_value"], Decimal("1000.00"))
        self.assertEqual(feb_returns["inspections"], 1)

        jan_profit = profit_report(start=self.JAN[0], end=self.JAN[1])
        feb_profit = profit_report(start=self.FEB[0], end=self.FEB[1])
        # January is never rewritten by the February return.
        self.assertEqual(jan_profit["gross_sales"], Decimal("1000.00"))
        self.assertEqual(jan_profit["net_sales"], Decimal("1000.00"))
        self.assertEqual(jan_profit["net_cogs_known"], Decimal("700.00"))
        self.assertEqual(jan_profit["estimated_profit"], Decimal("300.00"))
        # February carries only the return.
        self.assertEqual(feb_profit["gross_sales"], Decimal("0.00"))
        self.assertEqual(feb_profit["net_sales"], Decimal("-1000.00"))
        self.assertEqual(feb_profit["net_cogs_known"], Decimal("0.00"))
        self.assertEqual(feb_profit["estimated_profit"], Decimal("-1000.00"))

        # Delivery fees stay a separate indicator and never enter profit.
        jan_fees = delivery_fees_report(start=self.JAN[0], end=self.JAN[1])
        self.assertEqual(jan_fees["delivery_fees"], Decimal("25.00"))
        self.assertEqual(jan_fees["delivered_orders"], 1)
        self.assertTrue(jan_profit["delivery_fees_excluded"])
        self.assertEqual(jan_profit["estimated_profit"], Decimal("300.00"))

    def test_restock_and_refund_land_in_later_period(self):
        order, item = self._delivered_order(
            delivered_at=timezone.make_aware(datetime(2026, 1, 10, 12, 0)),
            quantity=10,
            unit_price="100.00",
            delivery_fee="0.00",
        )
        request, inspection_item = self._inspect(
            order,
            item,
            inspected_at=timezone.make_aware(datetime(2026, 2, 10, 12, 0)),
            quantity=10,
            restock=10,
        )
        self._restock(
            inspection_item,
            at=timezone.make_aware(datetime(2026, 2, 20, 12, 0)),
        )
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal("1000.00")
        )
        request.refresh_from_db()
        self._settle(
            request,
            "1000.00",
            at=timezone.make_aware(datetime(2026, 2, 25, 12, 0)),
        )

        jan_cogs = cogs_report(start=self.JAN[0], end=self.JAN[1])
        feb_cogs = cogs_report(start=self.FEB[0], end=self.FEB[1])
        self.assertEqual(jan_cogs["cogs_sold_known"], Decimal("700.00"))
        self.assertEqual(jan_cogs["restocked_cost_known"], Decimal("0.00"))
        self.assertEqual(jan_cogs["net_cogs_known"], Decimal("700.00"))
        self.assertEqual(feb_cogs["cogs_sold_known"], Decimal("0.00"))
        self.assertEqual(feb_cogs["restocked_cost_known"], Decimal("700.00"))
        self.assertEqual(feb_cogs["net_cogs_known"], Decimal("-700.00"))

        jan_refunds = refunds_report(start=self.JAN[0], end=self.JAN[1])
        feb_refunds = refunds_report(start=self.FEB[0], end=self.FEB[1])
        self.assertEqual(jan_refunds["refunds_settled"], Decimal("0.00"))
        self.assertEqual(feb_refunds["refunds_settled"], Decimal("1000.00"))
        self.assertEqual(feb_refunds["settled_refunds_count"], 1)

        jan_profit = profit_report(start=self.JAN[0], end=self.JAN[1])
        feb_profit = profit_report(start=self.FEB[0], end=self.FEB[1])
        self.assertEqual(jan_profit["estimated_profit"], Decimal("300.00"))
        # Feb: net sales -1000, net cogs -700 => -300. The settled refund is a
        # separate indicator and is NOT subtracted a second time.
        self.assertEqual(feb_profit["net_sales"], Decimal("-1000.00"))
        self.assertEqual(feb_profit["net_cogs_known"], Decimal("-700.00"))
        self.assertEqual(feb_profit["estimated_profit"], Decimal("-300.00"))


class ReportEfficiencyTests(TestCase):
    """build_financial_report must compute each component once, with identical
    results to the previous (duplicated) view logic and fewer DB queries."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="eff-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="eff-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Eff Zone",
            delivery_fee="25.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Eff Cat",
            slug="eff-cat",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Eff Product",
            slug="eff-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )
        order = Order.objects.create(
            order_number="EFF-1",
            customer=self.customer,
            delivery_zone=self.zone,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name=self.zone.name,
            delivery_fee=Decimal("25.00"),
            subtotal=Decimal("100.00"),
            discount_total=Decimal("0.00"),
            grand_total=Decimal("125.00"),
            status=Order.Status.DELIVERED,
        )
        OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal("1"),
            unit_price=Decimal("100.00"),
            cost_price=Decimal("70.00"),
            line_total=Decimal("100.00"),
        )
        history = OrderStatusHistory.objects.create(
            order=order,
            previous_status=Order.Status.CONFIRMED,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        OrderStatusHistory.objects.filter(pk=history.pk).update(
            created_at=timezone.make_aware(datetime(2026, 1, 10, 12, 0))
        )
        Expense.objects.create(
            category="إيجار",
            description="مصروف",
            amount=Decimal("20.00"),
            expense_date=date(2026, 1, 15),
            created_by=self.owner,
        )
        self.start = date(2026, 1, 1)
        self.end = date(2026, 2, 1)

    def _old_view_context(self):
        """Replicates the previous duplicated view logic."""
        return {
            "sales": reports_services.sales_report(
                start=self.start, end=self.end
            ),
            "returns": reports_services.returns_report(
                start=self.start, end=self.end
            ),
            "refunds": reports_services.refunds_report(
                start=self.start, end=self.end
            ),
            "cogs": reports_services.cogs_report(
                start=self.start, end=self.end
            ),
            "expenses": reports_services.expenses_report(
                start=self.start, end=self.end
            ),
            "delivery_fees": reports_services.delivery_fees_report(
                start=self.start, end=self.end
            ),
            "profit": reports_services.profit_report(
                start=self.start, end=self.end
            ),
        }

    def test_results_identical_before_and_after(self):
        old = self._old_view_context()
        new = build_financial_report(start=self.start, end=self.end)

        self.assertEqual(old, new)
        # Spot-check the profit keys the template relies on.
        self.assertEqual(
            new["profit"]["estimated_profit"], Decimal("10.00")
        )
        self.assertTrue(new["profit"]["delivery_fees_excluded"])
        self.assertEqual(new["delivery_fees"]["delivery_fees"], Decimal("25.00"))

    def test_components_computed_once(self):
        with mock.patch.object(
            reports_services, "sales_report", wraps=reports_services.sales_report
        ) as m_sales, mock.patch.object(
            reports_services,
            "returns_report",
            wraps=reports_services.returns_report,
        ) as m_returns, mock.patch.object(
            reports_services, "cogs_report", wraps=reports_services.cogs_report
        ) as m_cogs, mock.patch.object(
            reports_services,
            "expenses_report",
            wraps=reports_services.expenses_report,
        ) as m_expenses:
            reports_services.build_financial_report(
                start=self.start, end=self.end
            )

            self.assertEqual(m_sales.call_count, 1)
            self.assertEqual(m_returns.call_count, 1)
            self.assertEqual(m_cogs.call_count, 1)
            self.assertEqual(m_expenses.call_count, 1)

    def test_old_logic_computes_components_twice(self):
        """Documents the previous behaviour: the four components ran twice."""
        with mock.patch.object(
            reports_services, "sales_report", wraps=reports_services.sales_report
        ) as m_sales, mock.patch.object(
            reports_services,
            "returns_report",
            wraps=reports_services.returns_report,
        ) as m_returns, mock.patch.object(
            reports_services, "cogs_report", wraps=reports_services.cogs_report
        ) as m_cogs, mock.patch.object(
            reports_services,
            "expenses_report",
            wraps=reports_services.expenses_report,
        ) as m_expenses:
            self._old_view_context()

            self.assertEqual(m_sales.call_count, 2)
            self.assertEqual(m_returns.call_count, 2)
            self.assertEqual(m_cogs.call_count, 2)
            self.assertEqual(m_expenses.call_count, 2)

    def test_query_count_reduced(self):
        with CaptureQueriesContext(connection) as ctx_old:
            self._old_view_context()
        old_count = len(ctx_old)

        with CaptureQueriesContext(connection) as ctx_new:
            build_financial_report(start=self.start, end=self.end)
        new_count = len(ctx_new)

        self.assertLess(new_count, old_count)


class OwnerReportCommissionFormatTests(TestCase):
    """Owner report must show commission amounts with two decimals (money)."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="fmt-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="fmt-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def test_commission_amounts_use_money_format(self):
        order = Order.objects.create(
            order_number="FMT-1",
            customer=self.customer,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name="منطقة",
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal("200.00"),
            discount_total=Decimal("0.00"),
            grand_total=Decimal("200.00"),
            status=Order.Status.OUT_FOR_DELIVERY,
        )
        OrderItem.objects.create(
            order=order,
            product_name="منتج",
            option_name="1kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            quantity=Decimal("1"),
            unit_price=Decimal("200.00"),
            cost_price=Decimal("70.00"),
            line_total=Decimal("200.00"),
        )
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )

        self.client.force_login(self.owner)
        response = self.client.get(reverse("reports:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "10.00 جنيه")
        self.assertContains(response, "0.00 جنيه")