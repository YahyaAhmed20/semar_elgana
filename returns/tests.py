from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole
from audit.models import AuditLog
from catalog.models import Category, Product, ProductVariant
from delivery.models import DeliveryZone
from orders.models import Order, OrderItem

from .models import (
    ReturnInspection,
    ReturnInspectionItem,
    ReturnItem,
    ReturnReceipt,
    ReturnReceiptItem,
    ReturnRequest,
    ReturnRestockMovement,
    Refund,
)
from inventory.models import Inventory, StockMovement
from .services import (
    apply_restock,
    close_return_request,
    create_return_request,
    receive_return_items,
    record_inspection,
    review_return_request,
    settle_refund,
)

User = get_user_model()


class CreateReturnRequestTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ret-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.customer = User.objects.create_user(
            email="ret-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.other_customer = User.objects.create_user(
            email="ret-other@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Return Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Return Category",
            slug="return-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Return Product",
            slug="return-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

        self.order = self._make_order(quantity=10)

    def _make_order(self, *, quantity=10, status=Order.Status.DELIVERED):
        order = Order.objects.create(
            order_number=f"RET-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Return Recipient",
            phone="01000000000",
            address_details="Return Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=status,
        )

        OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(quantity),
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00") * Decimal(quantity),
        )

        return order

    def _item(self, order=None):
        return (order or self.order).items.first()

    def test_rejects_non_delivered_order(self):
        order = self._make_order(status=Order.Status.PENDING)

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=order.pk,
                items=[{
                    "order_item_id": self._item(order).pk,
                    "quantity": 1,
                }],
            )

        self.assertEqual(
            ReturnRequest.objects.filter(order=order).count(),
            0,
        )

    def test_accepts_delivered_order(self):
        request = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 3}],
        )

        self.assertEqual(request.status, ReturnRequest.Status.REQUESTED)
        self.assertEqual(
            request.owner_decision,
            ReturnRequest.OwnerDecision.PENDING,
        )

        item = ReturnItem.objects.get(return_request=request)

        self.assertIsNone(item.approved_quantity)
        self.assertEqual(item.requested_quantity, Decimal("3.000"))
        self.assertEqual(
            item.unit_value_snapshot,
            Decimal("100.00"),
        )

    def test_rejects_item_not_in_order(self):
        other_order = self._make_order()
        foreign_item = self._item(other_order)

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[{"order_item_id": foreign_item.pk, "quantity": 1}],
            )

    def test_rejects_invalid_quantities(self):
        for quantity in (0, -1, 11):
            with self.subTest(quantity=quantity):
                with self.assertRaises(ValidationError):
                    create_return_request(
                        customer=self.customer,
                        order_id=self.order.pk,
                        items=[{
                            "order_item_id": self._item().pk,
                            "quantity": quantity,
                        }],
                    )

    def test_pending_request_reserves_requested_quantity(self):
        create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[{"order_item_id": self._item().pk, "quantity": 1}],
            )

    def test_approved_request_reserves_approved_quantity_only(self):
        first = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        first.owner_decision = ReturnRequest.OwnerDecision.APPROVED
        first.save(update_fields=["owner_decision"])

        ReturnItem.objects.filter(return_request=first).update(
            approved_quantity=Decimal("4.000")
        )

        second = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 6}],
        )

        self.assertEqual(second.items.first().requested_quantity, 6)

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[{"order_item_id": self._item().pk, "quantity": 1}],
            )

    def test_rejected_request_does_not_reserve(self):
        first = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        first.owner_decision = ReturnRequest.OwnerDecision.REJECTED
        first.save(update_fields=["owner_decision"])

        second = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        self.assertIsNotNone(second.pk)

    def test_duplicate_item_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[
                    {"order_item_id": self._item().pk, "quantity": 1},
                    {"order_item_id": self._item().pk, "quantity": 1},
                ],
            )

        self.assertEqual(ReturnRequest.objects.count(), 0)

    def test_rollback_when_any_item_invalid(self):
        second_item = OrderItem.objects.create(
            order=self.order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(1),
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00"),
        )

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[
                    {"order_item_id": self._item().pk, "quantity": 11},
                    {"order_item_id": second_item.pk, "quantity": 1},
                ],
            )

        self.assertEqual(ReturnRequest.objects.count(), 0)
        self.assertEqual(ReturnItem.objects.count(), 0)

    def test_two_requests_cannot_exceed_available(self):
        create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=self.order.pk,
                items=[{"order_item_id": self._item().pk, "quantity": 1}],
            )

        self.assertEqual(ReturnRequest.objects.count(), 1)

    def test_non_customer_cannot_create(self):
        with self.assertRaises(PermissionDenied):
            create_return_request(
                customer=self.owner,
                order_id=self.order.pk,
                items=[{"order_item_id": self._item().pk, "quantity": 1}],
            )

    def test_other_customer_order_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.other_customer,
                order_id=self.order.pk,
                items=[{"order_item_id": self._item().pk, "quantity": 1}],
            )

    def test_approved_with_null_approved_quantity_does_not_crash(self):
        first = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        first.owner_decision = ReturnRequest.OwnerDecision.APPROVED
        first.save(update_fields=["owner_decision"])

        self.assertIsNone(
            ReturnItem.objects.get(return_request=first).approved_quantity
        )

        second = create_return_request(
            customer=self.customer,
            order_id=self.order.pk,
            items=[{"order_item_id": self._item().pk, "quantity": 10}],
        )

        self.assertIsNotNone(second.pk)

class ReviewReturnRequestTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="rev-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="rev-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="rev-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Review Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Review Category",
            slug="review-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Review Product",
            slug="review-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_order(self, *, quantities=(10,), status=Order.Status.DELIVERED):
        order = Order.objects.create(
            order_number=f"REV-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Review Recipient",
            phone="01000000000",
            address_details="Review Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=status,
        )

        for quantity in quantities:
            OrderItem.objects.create(
                order=order,
                product_name=self.product.name,
                option_name=self.variant.option_name,
                quantity_value=self.variant.quantity_value,
                variant=self.variant,
                unit=self.variant.unit,
                quantity=Decimal(quantity),
                unit_price=Decimal("100.00"),
                line_total=Decimal("100.00") * Decimal(quantity),
            )

        return order

    def _create(self, order, quantities):
        items = [
            {"order_item_id": item.pk, "quantity": quantity}
            for item, quantity in zip(order.items.all(), quantities)
        ]

        return create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=items,
        )

    def _approve(self, request, quantities):
        return_items = list(request.items.order_by("id"))

        items = [
            {"return_item_id": item.pk, "approved_quantity": quantity}
            for item, quantity in zip(return_items, quantities)
        ]

        return review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=items,
        )

    def test_full_approval(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        reviewed = self._approve(request, (10,))

        self.assertEqual(
            reviewed.owner_decision,
            ReturnRequest.OwnerDecision.APPROVED,
        )
        self.assertEqual(reviewed.status, ReturnRequest.Status.APPROVED)
        self.assertEqual(
            reviewed.items.first().approved_quantity,
            Decimal("10.000"),
        )

    def test_partial_approval_multiple_items(self):
        order = self._make_order(quantities=(10, 10))
        request = self._create(order, (5, 5))

        reviewed = self._approve(request, (2, 3))

        self.assertEqual(reviewed.status, ReturnRequest.Status.APPROVED)

        quantities = sorted(
            item.approved_quantity
            for item in reviewed.items.all()
        )

        self.assertEqual(
            quantities,
            [Decimal("2.000"), Decimal("3.000")],
        )

    def test_zero_quantity_for_individual_item_allowed(self):
        order = self._make_order(quantities=(10, 10))
        request = self._create(order, (5, 5))

        reviewed = self._approve(request, (0, 5))

        self.assertEqual(reviewed.status, ReturnRequest.Status.APPROVED)

    def test_reject_all_items(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        reviewed = review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="rejected",
        )

        self.assertEqual(
            reviewed.owner_decision,
            ReturnRequest.OwnerDecision.REJECTED,
        )
        self.assertEqual(reviewed.status, ReturnRequest.Status.REJECTED)
        self.assertEqual(
            reviewed.items.first().approved_quantity,
            Decimal("0.000"),
        )

    def test_missing_item_id_is_rejected(self):
        order = self._make_order(quantities=(10, 10))
        request = self._create(order, (5, 5))

        return_items = list(request.items.order_by("id"))

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[{
                    "return_item_id": return_items[0].pk,
                    "approved_quantity": 5,
                }],
            )

    def test_unexpected_item_id_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        return_item = request.items.first()

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[
                    {
                        "return_item_id": return_item.pk,
                        "approved_quantity": 5,
                    },
                    {
                        "return_item_id": 999999,
                        "approved_quantity": 5,
                    },
                ],
            )

    def test_invalid_quantities_are_rejected(self):
        for quantity in ("-1", "11", "abc", "NaN", "Infinity", "1.0001"):
            with self.subTest(quantity=quantity):
                order = self._make_order(quantities=(10,))
                request = self._create(order, (10,))
                return_item = request.items.first()

                with self.assertRaises(ValidationError):
                    review_return_request(
                        reviewer=self.owner,
                        return_request_id=request.pk,
                        decision="approved",
                        items=[{
                            "return_item_id": return_item.pk,
                            "approved_quantity": quantity,
                        }],
                    )

    def test_all_zero_approval_is_rejected(self):
        order = self._make_order(quantities=(10, 10))
        request = self._create(order, (5, 5))

        with self.assertRaises(ValidationError):
            self._approve(request, (0, 0))

    def test_already_reviewed_request_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))
        self._approve(request, (10,))

        with self.assertRaises(ValidationError):
            self._approve(request, (10,))

    def test_other_reservations_reduce_availability(self):
        order = self._make_order(quantities=(10,))
        first = self._create(order, (6,))
        second = self._create(order, (4,))

        self._approve(first, (6,))

        with self.assertRaises(ValidationError):
            self._approve(second, (5,))

    def test_rejection_releases_reservation(self):
        order = self._make_order(quantities=(10,))
        first = self._create(order, (10,))

        review_return_request(
            reviewer=self.owner,
            return_request_id=first.pk,
            decision="rejected",
        )

        second = self._create(order, (10,))

        self.assertIsNotNone(second.pk)

    def test_rollback_when_validation_fails(self):
        order = self._make_order(quantities=(10, 10))
        request = self._create(order, (5, 5))

        return_items = list(request.items.order_by("id"))

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[
                    {
                        "return_item_id": return_items[0].pk,
                        "approved_quantity": 6,
                    },
                    {
                        "return_item_id": return_items[1].pk,
                        "approved_quantity": 5,
                    },
                ],
            )

        request.refresh_from_db()

        self.assertEqual(
            request.owner_decision,
            ReturnRequest.OwnerDecision.PENDING,
        )
        self.assertTrue(
            request.items.filter(approved_quantity__isnull=True).count()
            == 2
        )

    def test_cross_order_item_integrity(self):
        order = self._make_order(quantities=(10,))
        other_order = self._make_order(quantities=(10,))

        request = ReturnRequest.objects.create(
            reference_number=f"RET-X-{uuid4().hex[:8].upper()}",
            order=order,
            customer=self.customer,
            submitted_by=self.customer,
            status=ReturnRequest.Status.REQUESTED,
            owner_decision=ReturnRequest.OwnerDecision.PENDING,
        )

        foreign_item = other_order.items.first()

        return_item = ReturnItem.objects.create(
            return_request=request,
            order_item=foreign_item,
            requested_quantity=Decimal("1.000"),
            approved_quantity=None,
            unit_value_snapshot=Decimal("100.00"),
        )

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[{
                    "return_item_id": return_item.pk,
                    "approved_quantity": 1,
                }],
            )

    def test_non_reviewer_cannot_review(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        with self.assertRaises(PermissionDenied):
            review_return_request(
                reviewer=self.customer,
                return_request_id=request.pk,
                decision="rejected",
            )

    def test_numeric_string_item_id_is_accepted(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))
        return_item = request.items.first()

        reviewed = review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": str(return_item.pk),
                "approved_quantity": 10,
            }],
        )

        self.assertEqual(reviewed.status, ReturnRequest.Status.APPROVED)

    def test_duplicate_id_after_normalization_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))
        return_item = request.items.first()

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[
                    {
                        "return_item_id": return_item.pk,
                        "approved_quantity": 5,
                    },
                    {
                        "return_item_id": str(return_item.pk),
                        "approved_quantity": 5,
                    },
                ],
            )

    def test_invalid_item_id_formats_are_rejected(self):
        for bad_id in ("abc", "1.5", True, None, [], {}):
            with self.subTest(bad_id=bad_id):
                order = self._make_order(quantities=(10,))
                request = self._create(order, (10,))

                with self.assertRaises(ValidationError):
                    review_return_request(
                        reviewer=self.owner,
                        return_request_id=request.pk,
                        decision="approved",
                        items=[{
                            "return_item_id": bad_id,
                            "approved_quantity": 5,
                        }],
                    )

    def test_extremely_large_decimal_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))
        return_item = request.items.first()

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[{
                    "return_item_id": return_item.pk,
                    "approved_quantity": "1e999999",
                }],
            )

    def test_unicode_digit_id_is_rejected(self):
        for bad_id in ("\u00b2", "\u0661\u0665"):
            with self.subTest(bad_id=bad_id):
                order = self._make_order(quantities=(10,))
                request = self._create(order, (10,))

                with self.assertRaises(ValidationError):
                    review_return_request(
                        reviewer=self.owner,
                        return_request_id=request.pk,
                        decision="approved",
                        items=[{
                            "return_item_id": bad_id,
                            "approved_quantity": 5,
                        }],
                    )

    def test_extremely_long_numeric_id_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        with self.assertRaises(ValidationError):
            review_return_request(
                reviewer=self.owner,
                return_request_id=request.pk,
                decision="approved",
                items=[{
                    "return_item_id": "9" * 5000,
                    "approved_quantity": 5,
                }],
            )

    def test_zero_and_negative_ids_are_rejected(self):
        for bad_id in (0, -1, "0", "-1"):
            with self.subTest(bad_id=bad_id):
                order = self._make_order(quantities=(10,))
                request = self._create(order, (10,))

                with self.assertRaises(ValidationError):
                    review_return_request(
                        reviewer=self.owner,
                        return_request_id=request.pk,
                        decision="approved",
                        items=[{
                            "return_item_id": bad_id,
                            "approved_quantity": 5,
                        }],
                    )

    def test_trimmed_ascii_numeric_id_is_accepted(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))
        return_item = request.items.first()

        reviewed = review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": f"  {return_item.pk}  ",
                "approved_quantity": 10,
            }],
        )

        self.assertEqual(reviewed.status, ReturnRequest.Status.APPROVED)

class ReceiveReturnItemsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="rcv-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="rcv-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="rcv-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Receive Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Receive Category",
            slug="receive-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Receive Product",
            slug="receive-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_order(self, *, quantities=(10,), status=Order.Status.DELIVERED):
        order = Order.objects.create(
            order_number=f"RCV-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Receive Recipient",
            phone="01000000000",
            address_details="Receive Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=status,
        )

        for quantity in quantities:
            OrderItem.objects.create(
                order=order,
                product_name=self.product.name,
                option_name=self.variant.option_name,
                quantity_value=self.variant.quantity_value,
                variant=self.variant,
                unit=self.variant.unit,
                quantity=Decimal(quantity),
                unit_price=Decimal("100.00"),
                line_total=Decimal("100.00") * Decimal(quantity),
            )

        return order

    def _create(self, order, quantities):
        items = [
            {"order_item_id": item.pk, "quantity": quantity}
            for item, quantity in zip(order.items.all(), quantities)
        ]

        return create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=items,
        )

    def _approve(self, request, quantities):
        return_items = list(request.items.order_by("id"))

        items = [
            {"return_item_id": item.pk, "approved_quantity": quantity}
            for item, quantity in zip(return_items, quantities)
        ]

        return review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=items,
        )

    def _receive(self, request, quantities, receiver=None):
        return_items = list(request.items.order_by("id"))

        items = [
            {"return_item_id": item.pk, "quantity": quantity}
            for item, quantity in zip(return_items, quantities)
        ]

        return receive_return_items(
            receiver=receiver or self.staff,
            return_request_id=request.pk,
            items=items,
        )

    def test_full_receipt(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        receipt = self._receive(request, (10,))

        self.assertEqual(
            ReturnReceiptItem.objects.filter(receipt=receipt).count(),
            1,
        )
        self.assertEqual(
            receipt.items.first().received_quantity,
            Decimal("10.000"),
        )

    def test_partial_receipt(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        receipt = self._receive(request, (4,))

        self.assertEqual(
            receipt.items.first().received_quantity,
            Decimal("4.000"),
        )

    def test_multiple_receipts_equal_approved(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        self._receive(request, (4,))
        self._receive(request, (6,))

        self.assertEqual(
            ReturnReceiptItem.objects.filter(
                return_item__return_request=request
            ).count(),
            2,
        )

    def test_cumulative_exceeding_approval_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        self._receive(request, (6,))

        with self.assertRaises(ValidationError):
            self._receive(request, (5,))

    def test_unapproved_request_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        with self.assertRaises(ValidationError):
            self._receive(request, (1,))

    def test_rejected_request_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="rejected",
        )

        with self.assertRaises(ValidationError):
            self._receive(request, (1,))

    def test_zero_approved_quantity_is_rejected(self):
        order = self._make_order(quantities=(10, 10))
        request = self._approve(self._create(order, (5, 5)), (0, 5))

        with self.assertRaises(ValidationError):
            self._receive(request, (1, 5))

    def test_null_approved_quantity_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._create(order, (10,))

        ReturnRequest.objects.filter(pk=request.pk).update(
            owner_decision=ReturnRequest.OwnerDecision.APPROVED,
            status=ReturnRequest.Status.APPROVED,
        )

        with self.assertRaises(ValidationError):
            self._receive(request, (1,))

    def test_invalid_quantities_are_rejected(self):
        for quantity in (0, -1, "NaN", "Infinity", "1.0001", "abc"):
            with self.subTest(quantity=quantity):
                order = self._make_order(quantities=(10,))
                request = self._approve(
                    self._create(order, (10,)),
                    (10,),
                )

                with self.assertRaises(ValidationError):
                    self._receive(request, (quantity,))

    def test_duplicate_ids_are_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))
        return_item = request.items.first()

        with self.assertRaises(ValidationError):
            receive_return_items(
                receiver=self.staff,
                return_request_id=request.pk,
                items=[
                    {"return_item_id": return_item.pk, "quantity": 1},
                    {"return_item_id": str(return_item.pk), "quantity": 1},
                ],
            )

    def test_invalid_and_unexpected_ids_are_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        with self.assertRaises(ValidationError):
            receive_return_items(
                receiver=self.staff,
                return_request_id=request.pk,
                items=[{"return_item_id": "abc", "quantity": 1}],
            )

        with self.assertRaises(ValidationError):
            receive_return_items(
                receiver=self.staff,
                return_request_id=request.pk,
                items=[{"return_item_id": 999999, "quantity": 1}],
            )

    def test_non_authorized_receiver_is_rejected(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        with self.assertRaises(PermissionDenied):
            self._receive(request, (1,), receiver=self.customer)

    def test_cross_request_item_is_rejected(self):
        order = self._make_order(quantities=(10, 10))
        first = self._approve(self._create(order, (5, 5)), (5, 5))
        second = self._approve(self._create(order, (5, 5)), (5, 5))

        foreign_item = second.items.first()

        with self.assertRaises(ValidationError):
            receive_return_items(
                receiver=self.staff,
                return_request_id=first.pk,
                items=[{"return_item_id": foreign_item.pk, "quantity": 1}],
            )

    def test_cross_order_item_is_rejected(self):
        order = self._make_order(quantities=(10,))
        other_order = self._make_order(quantities=(10,))

        request = ReturnRequest.objects.create(
            reference_number=f"RET-X-{uuid4().hex[:8].upper()}",
            order=order,
            customer=self.customer,
            submitted_by=self.customer,
            status=ReturnRequest.Status.APPROVED,
            owner_decision=ReturnRequest.OwnerDecision.APPROVED,
        )

        return_item = ReturnItem.objects.create(
            return_request=request,
            order_item=other_order.items.first(),
            requested_quantity=Decimal("1.000"),
            approved_quantity=Decimal("1.000"),
            unit_value_snapshot=Decimal("100.00"),
        )

        with self.assertRaises(ValidationError):
            receive_return_items(
                receiver=self.staff,
                return_request_id=request.pk,
                items=[{"return_item_id": return_item.pk, "quantity": 1}],
            )

    def test_rollback_leaves_no_receipt(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        with self.assertRaises(ValidationError):
            self._receive(request, (11,))

        self.assertEqual(ReturnReceipt.objects.count(), 0)
        self.assertEqual(ReturnReceiptItem.objects.count(), 0)

    def test_order_status_unchanged(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        self._receive(request, (10,))

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.DELIVERED)

    def test_locked_eligibility_recheck_rejects_non_approved(self):
        order = self._make_order(quantities=(10,))
        request = self._approve(self._create(order, (10,)), (10,))

        class _FakeLocked:
            def select_related(self, *args, **kwargs):
                return self

            def get(self, pk):
                instance = ReturnRequest.objects.get(pk=pk)
                instance.owner_decision = (
                    ReturnRequest.OwnerDecision.PENDING
                )
                instance.status = ReturnRequest.Status.REQUESTED
                return instance

        with patch.object(
            ReturnRequest.objects,
            "select_for_update",
            return_value=_FakeLocked(),
        ):
            with self.assertRaises(ValidationError):
                receive_return_items(
                    receiver=self.staff,
                    return_request_id=request.pk,
                    items=[{
                        "return_item_id": request.items.first().pk,
                        "quantity": 1,
                    }],
                )

        self.assertEqual(ReturnReceipt.objects.count(), 0)

class RecordInspectionTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="insp-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="insp-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="insp-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Inspect Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Inspect Category",
            slug="inspect-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Inspect Product",
            slug="inspect-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_order(self, *, quantities=(10,)):
        order = Order.objects.create(
            order_number=f"INSP-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Inspect Recipient",
            phone="01000000000",
            address_details="Inspect Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=Order.Status.DELIVERED,
        )

        for quantity in quantities:
            OrderItem.objects.create(
                order=order,
                product_name=self.product.name,
                option_name=self.variant.option_name,
                quantity_value=self.variant.quantity_value,
                variant=self.variant,
                unit=self.variant.unit,
                quantity=Decimal(quantity),
                unit_price=Decimal("100.00"),
                line_total=Decimal("100.00") * Decimal(quantity),
            )

        return order

    def _prepare(self, quantities=(10,), approved=None):
        order = self._make_order(quantities=quantities)

        items = [
            {"order_item_id": item.pk, "quantity": quantity}
            for item, quantity in zip(order.items.all(), quantities)
        ]

        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=items,
        )

        return_items = list(request.items.order_by("id"))
        approved = approved or quantities

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[
                {
                    "return_item_id": item.pk,
                    "approved_quantity": quantity,
                }
                for item, quantity in zip(return_items, approved)
            ],
        )

        receipt = receive_return_items(
            receiver=self.staff,
            return_request_id=request.pk,
            items=[
                {"return_item_id": item.pk, "quantity": quantity}
                for item, quantity in zip(return_items, approved)
            ],
        )

        return order, request, receipt

    def _inspect(self, receipt, quantities, damaged=None, restock=None):
        receipt_items = list(receipt.items.order_by("id"))

        items = []
        for index, item in enumerate(receipt_items):
            items.append({
                "receipt_item_id": item.pk,
                "inspected_quantity": quantities[index],
                "damaged_quantity": (
                    damaged[index] if damaged else 0
                ),
                "restock_eligible_quantity": (
                    restock[index] if restock else 0
                ),
            })

        return record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=items,
        )

    def test_full_inspection_returns_order(self):
        order, _, receipt = self._prepare()

        self._inspect(receipt, (10,))

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.RETURNED)

    def test_partial_inspection_marks_partially_returned(self):
        order, _, receipt = self._prepare()

        self._inspect(receipt, (4,))

        order.refresh_from_db()

        self.assertEqual(
            order.status,
            Order.Status.PARTIALLY_RETURNED,
        )

    def test_multiple_inspections_same_receipt(self):
        order, _, receipt = self._prepare()

        self._inspect(receipt, (4,))
        self._inspect(receipt, (6,))

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.RETURNED)

    def test_cumulative_exceeding_received_is_rejected(self):
        _, _, receipt = self._prepare()

        self._inspect(receipt, (6,))

        with self.assertRaises(ValidationError):
            self._inspect(receipt, (5,))

    def test_damaged_exceeding_inspected_is_rejected(self):
        _, _, receipt = self._prepare()

        with self.assertRaises(ValidationError):
            self._inspect(receipt, (5,), damaged=(6,))

    def test_restock_exceeding_undamaged_is_rejected(self):
        _, _, receipt = self._prepare()

        with self.assertRaises(ValidationError):
            self._inspect(receipt, (5,), damaged=(2,), restock=(4,))

    def test_invalid_quantities_are_rejected(self):
        for quantity in (0, -1, "NaN", "Infinity", "1.0001", "abc"):
            with self.subTest(quantity=quantity):
                _, _, receipt = self._prepare()

                with self.assertRaises(ValidationError):
                    self._inspect(receipt, (quantity,))

    def test_duplicate_and_unexpected_ids_are_rejected(self):
        _, _, receipt = self._prepare()
        receipt_item = receipt.items.first()

        with self.assertRaises(ValidationError):
            record_inspection(
                inspector=self.staff,
                receipt_id=receipt.pk,
                items=[
                    {
                        "receipt_item_id": receipt_item.pk,
                        "inspected_quantity": 1,
                        "damaged_quantity": 0,
                        "restock_eligible_quantity": 0,
                    },
                    {
                        "receipt_item_id": str(receipt_item.pk),
                        "inspected_quantity": 1,
                        "damaged_quantity": 0,
                        "restock_eligible_quantity": 0,
                    },
                ],
            )

        with self.assertRaises(ValidationError):
            record_inspection(
                inspector=self.staff,
                receipt_id=receipt.pk,
                items=[{
                    "receipt_item_id": 999999,
                    "inspected_quantity": 1,
                    "damaged_quantity": 0,
                    "restock_eligible_quantity": 0,
                }],
            )

    def test_non_authorized_inspector_is_rejected(self):
        _, _, receipt = self._prepare()

        with self.assertRaises(PermissionDenied):
            record_inspection(
                inspector=self.customer,
                receipt_id=receipt.pk,
                items=[{
                    "receipt_item_id": receipt.items.first().pk,
                    "inspected_quantity": 1,
                    "damaged_quantity": 0,
                    "restock_eligible_quantity": 0,
                }],
            )

    def test_unapproved_request_cannot_be_inspected(self):
        order = self._make_order()
        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{
                "order_item_id": order.items.first().pk,
                "quantity": 10,
            }],
        )

        with self.assertRaises(ValidationError):
            record_inspection(
                inspector=self.staff,
                receipt_id=request.pk,
                items=[{
                    "receipt_item_id": 1,
                    "inspected_quantity": 1,
                    "damaged_quantity": 0,
                    "restock_eligible_quantity": 0,
                }],
            )

    def test_rollback_leaves_no_inspection(self):
        order, _, receipt = self._prepare()

        with self.assertRaises(ValidationError):
            self._inspect(receipt, (11,))

        self.assertEqual(ReturnInspection.objects.count(), 0)
        self.assertEqual(ReturnInspectionItem.objects.count(), 0)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)

    def test_receipt_alone_does_not_change_order_status(self):
        order, _, _ = self._prepare()

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.DELIVERED)

    def test_partial_then_full_across_items(self):
        order, _, receipt = self._prepare(quantities=(10, 10))

        first_item, second_item = list(
            receipt.items.order_by("id")
        )

        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": first_item.pk,
                "inspected_quantity": 10,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )

        order.refresh_from_db()
        self.assertEqual(
            order.status,
            Order.Status.PARTIALLY_RETURNED,
        )

        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": second_item.pk,
                "inspected_quantity": 10,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.RETURNED)

    def test_locked_eligibility_recheck_rejects_non_approved(self):
        _, _, receipt = self._prepare()

        class _FakeLocked:
            def select_related(self, *args, **kwargs):
                return self

            def get(self, pk):
                instance = ReturnRequest.objects.get(pk=pk)
                instance.owner_decision = (
                    ReturnRequest.OwnerDecision.PENDING
                )
                instance.status = ReturnRequest.Status.REQUESTED
                return instance

        with patch.object(
            ReturnRequest.objects,
            "select_for_update",
            return_value=_FakeLocked(),
        ):
            with self.assertRaises(ValidationError):
                record_inspection(
                    inspector=self.staff,
                    receipt_id=receipt.pk,
                    items=[{
                        "receipt_item_id": receipt.items.first().pk,
                        "inspected_quantity": 1,
                        "damaged_quantity": 0,
                        "restock_eligible_quantity": 0,
                    }],
                )

        self.assertEqual(ReturnInspection.objects.count(), 0)

class ApplyRestockTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="rst-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="rst-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="rst-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Restock Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Restock Category",
            slug="restock-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Restock Product",
            slug="restock-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _prepare(self, quantities=(10,), eligible=None):
        order = Order.objects.create(
            order_number=f"RST-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Restock Recipient",
            phone="01000000000",
            address_details="Restock Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=Order.Status.DELIVERED,
        )

        for quantity in quantities:
            OrderItem.objects.create(
                order=order,
                product_name=self.product.name,
                option_name=self.variant.option_name,
                quantity_value=self.variant.quantity_value,
                variant=self.variant,
                unit=self.variant.unit,
                quantity=Decimal(quantity),
                unit_price=Decimal("100.00"),
                line_total=Decimal("100.00") * Decimal(quantity),
            )

        items = [
            {"order_item_id": item.pk, "quantity": quantity}
            for item, quantity in zip(order.items.all(), quantities)
        ]

        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=items,
        )

        return_items = list(request.items.order_by("id"))

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[
                {"return_item_id": item.pk, "approved_quantity": quantity}
                for item, quantity in zip(return_items, quantities)
            ],
        )

        receipt = receive_return_items(
            receiver=self.staff,
            return_request_id=request.pk,
            items=[
                {"return_item_id": item.pk, "quantity": quantity}
                for item, quantity in zip(return_items, quantities)
            ],
        )

        eligible = eligible or quantities
        receipt_items = list(receipt.items.order_by("id"))

        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[
                {
                    "receipt_item_id": item.pk,
                    "inspected_quantity": quantity,
                    "damaged_quantity": 0,
                    "restock_eligible_quantity": eligible_qty,
                }
                for item, quantity, eligible_qty in zip(
                    receipt_items, quantities, eligible
                )
            ],
        )

        inspection_items = list(
            ReturnInspectionItem.objects.order_by("pk")
        )

        return order, request, inspection_items

    def test_full_restock_success(self):
        order, _, inspection_items = self._prepare()

        result = apply_restock(
            actor=self.staff,
            inspection_item_ids=[inspection_items[0].pk],
        )

        self.assertEqual(len(result["restocked"]), 1)
        self.assertEqual(
            result["restocked"][0]["quantity"],
            Decimal("10.000"),
        )

        movement = ReturnRestockMovement.objects.get()

        self.assertEqual(
            movement.stock_movement.movement_type,
            StockMovement.MovementType.ADDITION,
        )
        self.assertEqual(
            Inventory.objects.get(variant=self.variant).quantity,
            Decimal("10.000"),
        )

    def test_multiple_items_restocked(self):
        _, _, inspection_items = self._prepare(
            quantities=(10, 10),
            eligible=(5, 5),
        )

        result = apply_restock(
            actor=self.staff,
            inspection_item_ids=[item.pk for item in inspection_items],
        )

        self.assertEqual(len(result["restocked"]), 2)
        self.assertEqual(
            ReturnRestockMovement.objects.count(),
            2,
        )

    def test_zero_remaining_is_skipped(self):
        _, _, inspection_items = self._prepare(eligible=(0,))

        result = apply_restock(
            actor=self.staff,
            inspection_item_ids=[inspection_items[0].pk],
        )

        self.assertEqual(result["restocked"], [])
        self.assertEqual(result["skipped"], [inspection_items[0].pk])
        self.assertEqual(ReturnRestockMovement.objects.count(), 0)

    def test_repeated_call_does_not_duplicate(self):
        _, _, inspection_items = self._prepare()

        apply_restock(
            actor=self.staff,
            inspection_item_ids=[inspection_items[0].pk],
        )

        second = apply_restock(
            actor=self.staff,
            inspection_item_ids=[inspection_items[0].pk],
        )

        self.assertEqual(second["restocked"], [])
        self.assertEqual(ReturnRestockMovement.objects.count(), 1)
        self.assertEqual(
            ReturnRestockMovement.objects.get().quantity,
            Decimal("10.000"),
        )

    def test_missing_variant_is_rejected(self):
        order, _, inspection_items = self._prepare()

        OrderItem.objects.filter(order=order).update(variant=None)

        with self.assertRaises(ValidationError):
            apply_restock(
                actor=self.staff,
                inspection_item_ids=[inspection_items[0].pk],
            )

    def test_invalid_duplicate_and_missing_ids_are_rejected(self):
        _, _, inspection_items = self._prepare()
        item_id = inspection_items[0].pk

        for bad_ids in ([], ["abc"], [0], [item_id, item_id], [999999]):
            with self.subTest(bad_ids=bad_ids):
                with self.assertRaises(ValidationError):
                    apply_restock(
                        actor=self.staff,
                        inspection_item_ids=bad_ids,
                    )

    def test_customer_actor_is_rejected(self):
        _, _, inspection_items = self._prepare()

        with self.assertRaises(PermissionDenied):
            apply_restock(
                actor=self.customer,
                inspection_item_ids=[inspection_items[0].pk],
            )

    def test_rollback_when_restock_record_creation_fails(self):
        _, _, inspection_items = self._prepare()

        with patch(
            "returns.services.ReturnRestockMovement.objects.create",
            side_effect=RuntimeError("SIMULATED_RESTOCK_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                apply_restock(
                    actor=self.staff,
                    inspection_item_ids=[inspection_items[0].pk],
                )

        self.assertEqual(ReturnRestockMovement.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(
            Inventory.objects.filter(variant=self.variant).count(),
            0,
        )

    def test_order_and_request_status_unchanged(self):
        order, request, inspection_items = self._prepare()

        apply_restock(
            actor=self.staff,
            inspection_item_ids=[inspection_items[0].pk],
        )

        order.refresh_from_db()
        request.refresh_from_db()

        self.assertEqual(order.status, Order.Status.RETURNED)
        self.assertEqual(
            request.owner_decision,
            ReturnRequest.OwnerDecision.APPROVED,
        )
        self.assertEqual(request.status, ReturnRequest.Status.APPROVED)

    def test_existing_movements_exceeding_eligible_are_rejected(self):
        _, _, inspection_items = self._prepare(eligible=(10,))
        item = inspection_items[0]

        movement = StockMovement.objects.create(
            variant=self.variant,
            movement_type=StockMovement.MovementType.ADDITION,
            quantity_before=Decimal("0.000"),
            quantity_after=Decimal("11.000"),
            reason="manual over-restock",
        )

        ReturnRestockMovement.objects.create(
            inspection_item=item,
            stock_movement=movement,
            quantity=Decimal("11.000"),
        )

        with self.assertRaises(ValidationError):
            apply_restock(
                actor=self.staff,
                inspection_item_ids=[item.pk],
            )

class SettleRefundTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="set-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="set-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="set-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Settle Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Settle Category",
            slug="settle-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Settle Product",
            slug="settle-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_request(self, *, status=Order.Status.DELIVERED):
        order = Order.objects.create(
            order_number=f"SET-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Settle Recipient",
            phone="01000000000",
            address_details="Settle Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=status,
        )

        order_item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(10),
            unit_price=Decimal("100.00"),
            line_total=Decimal("1000.00"),
        )

        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": order_item.pk, "quantity": 10}],
        )

        return order, request

    def _approve(self, request, approved_amount="100.00"):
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

    def test_full_settlement_marks_refunded(self):
        _, request = self._make_request()
        self._approve(request)

        refund = settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="100.00",
            note="full",
        )

        request.refresh_from_db()

        self.assertEqual(request.status, ReturnRequest.Status.REFUNDED)
        self.assertEqual(refund.status, Refund.Status.SETTLED)
        self.assertEqual(refund.method, Refund.Method.CASH)
        self.assertEqual(refund.performed_by, self.staff)
        self.assertEqual(refund.note, "full")
        self.assertEqual(refund.amount, Decimal("100.00"))

    def test_partial_settlement_keeps_approved(self):
        _, request = self._make_request()
        self._approve(request)

        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="40.00",
        )

        request.refresh_from_db()

        self.assertEqual(request.status, ReturnRequest.Status.APPROVED)

    def test_multiple_partial_settlements_complete(self):
        _, request = self._make_request()
        self._approve(request)

        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="40.00",
        )
        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="60.00",
        )

        request.refresh_from_db()

        self.assertEqual(request.status, ReturnRequest.Status.REFUNDED)
        self.assertEqual(Refund.objects.count(), 2)

    def test_exceeding_remaining_is_rejected(self):
        _, request = self._make_request()
        self._approve(request)

        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="60.00",
        )

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="41.00",
            )

    def test_null_and_zero_approved_amount_rejected(self):
        _, request = self._make_request()
        self._approve(request, approved_amount="0.00")

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="1.00",
            )

    def test_invalid_amounts_rejected(self):
        for amount in ("0", "-1", "NaN", "Infinity", "1.001", "abc"):
            with self.subTest(amount=amount):
                _, request = self._make_request()
                self._approve(request)

                with self.assertRaises(ValidationError):
                    settle_refund(
                        actor=self.staff,
                        return_request_id=request.pk,
                        amount=amount,
                    )

    def test_customer_cannot_settle(self):
        _, request = self._make_request()
        self._approve(request)

        with self.assertRaises(PermissionDenied):
            settle_refund(
                actor=self.customer,
                return_request_id=request.pk,
                amount="10.00",
            )

    def test_unapproved_request_rejected(self):
        _, request = self._make_request()

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="10.00",
            )

    def test_rollback_when_refund_creation_fails(self):
        _, request = self._make_request()
        self._approve(request)

        with patch(
            "returns.services.Refund.objects.create",
            side_effect=RuntimeError("SIMULATED_REFUND_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                settle_refund(
                    actor=self.staff,
                    return_request_id=request.pk,
                    amount="100.00",
                )

        self.assertEqual(Refund.objects.count(), 0)

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.APPROVED)

    def test_repeated_settlement_cannot_exceed(self):
        _, request = self._make_request()
        self._approve(request)

        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="100.00",
        )

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="1.00",
            )

        self.assertEqual(Refund.objects.count(), 1)

    def test_null_approved_amount_is_rejected(self):
        _, request = self._make_request()

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="approved",
            items=[{
                "return_item_id": request.items.first().pk,
                "approved_quantity": 10,
            }],
        )

        request.refresh_from_db()
        self.assertIsNone(request.approved_amount)

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="10.00",
            )

    def test_rejected_request_is_rejected(self):
        _, request = self._make_request()

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="rejected",
        )

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="10.00",
            )

    def test_trailing_zero_precision_is_rejected(self):
        _, request = self._make_request()
        self._approve(request)

        with self.assertRaises(ValidationError):
            settle_refund(
                actor=self.staff,
                return_request_id=request.pk,
                amount="1.000",
            )

class CloseReturnRequestTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="cls-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="cls-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="cls-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Close Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )

        category = Category.objects.create(
            name="Close Category",
            slug="close-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Close Product",
            slug="close-product",
            category=category,
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_order(self, quantity=10):
        order = Order.objects.create(
            order_number=f"CLS-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Close Recipient",
            phone="01000000000",
            address_details="Close Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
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
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00") * Decimal(quantity),
        )

        request = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{"order_item_id": item.pk, "quantity": quantity}],
        )

        return order, request

    def _approve(self, request, approved_amount="100.00"):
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
            approved_amount=(
                Decimal(approved_amount)
                if approved_amount is not None
                else None
            )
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

    def _inspect(self, request, quantity=10):
        receipt = ReturnReceipt.objects.get(return_request=request)
        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt.items.first().pk,
                "inspected_quantity": quantity,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )

    def _settle(self, request, amount="100.00"):
        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount=amount,
        )

    def _eligible_refunded(self):
        order, request = self._make_order()
        self._approve(request)
        self._receive(request)
        self._inspect(request)
        self._settle(request)
        request.refresh_from_db()
        return order, request

    def test_close_rejected_success(self):
        _, request = self._make_order()
        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="rejected",
        )

        closed = close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        self.assertEqual(closed.status, ReturnRequest.Status.CLOSED)

    def test_close_refunded_success(self):
        _, request = self._eligible_refunded()

        closed = close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        self.assertEqual(closed.status, ReturnRequest.Status.CLOSED)

    def test_close_settled_success(self):
        _, request = self._eligible_refunded()
        ReturnRequest.objects.filter(pk=request.pk).update(
            status=ReturnRequest.Status.SETTLED
        )

        closed = close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        self.assertEqual(closed.status, ReturnRequest.Status.CLOSED)

    def test_reject_requested(self):
        _, request = self._make_order()

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_reject_under_review(self):
        _, request = self._make_order()
        ReturnRequest.objects.filter(pk=request.pk).update(
            status=ReturnRequest.Status.UNDER_REVIEW
        )

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_reject_approved(self):
        _, request = self._make_order()
        self._approve(request)

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_reject_incomplete_receipt(self):
        order, request = self._make_order()
        self._approve(request)
        self._receive(request, quantity=5)
        ReturnRequest.objects.filter(pk=request.pk).update(
            status=ReturnRequest.Status.REFUNDED
        )

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_reject_incomplete_inspection(self):
        _, request = self._make_order()
        self._approve(request)
        self._receive(request)
        self._inspect(request, quantity=5)
        ReturnRequest.objects.filter(pk=request.pk).update(
            status=ReturnRequest.Status.REFUNDED
        )

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_reject_unsettled_positive_amount(self):
        _, request = self._make_order()
        self._approve(request)
        self._receive(request)
        self._inspect(request)
        ReturnRequest.objects.filter(pk=request.pk).update(
            status=ReturnRequest.Status.REFUNDED
        )

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

    def test_zero_and_null_approved_amount_close(self):
        for approved_amount in ("0.00", None):
            with self.subTest(approved_amount=approved_amount):
                _, request = self._make_order()
                self._approve(request, approved_amount=approved_amount)
                self._receive(request)
                self._inspect(request)
                ReturnRequest.objects.filter(pk=request.pk).update(
                    status=ReturnRequest.Status.REFUNDED
                )

                closed = close_return_request(
                    actor=self.staff,
                    return_request_id=request.pk,
                )

                self.assertEqual(
                    closed.status,
                    ReturnRequest.Status.CLOSED,
                )

    def test_customer_cannot_close(self):
        _, request = self._make_order()

        with self.assertRaises(PermissionDenied):
            close_return_request(
                actor=self.customer,
                return_request_id=request.pk,
            )

    def test_closed_request_no_longer_reserves(self):
        order, request = self._eligible_refunded()
        close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        Order.objects.filter(pk=order.pk).update(
            status=Order.Status.DELIVERED
        )

        second = create_return_request(
            customer=self.customer,
            order_id=order.pk,
            items=[{
                "order_item_id": order.items.first().pk,
                "quantity": 10,
            }],
        )

        self.assertIsNotNone(second.pk)

    def test_order_status_unchanged(self):
        order, request = self._eligible_refunded()
        order.refresh_from_db()
        before = order.status

        close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        order.refresh_from_db()
        self.assertEqual(order.status, before)

    def test_refund_records_unchanged(self):
        _, request = self._eligible_refunded()
        before = list(
            Refund.objects
            .filter(return_request=request)
            .values_list("amount", "status")
        )

        close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        after = list(
            Refund.objects
            .filter(return_request=request)
            .values_list("amount", "status")
        )

        self.assertEqual(before, after)

    def test_rollback_when_lock_fails(self):
        _, request = self._eligible_refunded()

        with patch(
            "returns.services.ReturnRequest.objects.select_for_update",
            side_effect=RuntimeError("SIMULATED_CLOSE_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                close_return_request(
                    actor=self.staff,
                    return_request_id=request.pk,
                )

        request.refresh_from_db()
        self.assertNotEqual(
            request.status,
            ReturnRequest.Status.CLOSED,
        )

    def test_repeated_close_is_idempotent(self):
        _, request = self._eligible_refunded()

        first = close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )
        second = close_return_request(
            actor=self.staff,
            return_request_id=request.pk,
        )

        self.assertEqual(first.status, ReturnRequest.Status.CLOSED)
        self.assertEqual(second.status, ReturnRequest.Status.CLOSED)

    def test_null_approved_quantity_cannot_close(self):
        _, request = self._eligible_refunded()

        ReturnItem.objects.filter(return_request=request).update(
            approved_quantity=None
        )

        with self.assertRaises(ValidationError):
            close_return_request(
                actor=self.staff,
                return_request_id=request.pk,
            )

        request.refresh_from_db()
        self.assertNotEqual(
            request.status,
            ReturnRequest.Status.CLOSED,
        )


class ReturnsAuditTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ret-audit-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="ret-audit-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="ret-audit-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Ret Audit Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Ret Audit Category",
            slug="ret-audit-category",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Ret Audit Product",
            slug="ret-audit-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_delivered_order(self, quantity=10):
        order = Order.objects.create(
            order_number=f"RET-AUD-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Ret Audit Recipient",
            phone="01000000000",
            address_details="Ret Audit Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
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
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00") * Decimal(quantity),
        )
        return order, item

    def _create_request(self, order, item, quantity=10):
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

    def _inspect_full(self, receipt, quantity=10, restock=0):
        receipt_item = receipt.items.first()
        return record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt_item.pk,
                "inspected_quantity": quantity,
                "damaged_quantity": 0,
                "restock_eligible_quantity": restock,
            }],
        )

    def _full_refunded_request(self, quantity=10, amount="100.00"):
        order, item = self._make_delivered_order(quantity=quantity)
        request = self._create_request(order, item, quantity=quantity)
        self._approve(request, quantity=quantity)
        receipt = self._receive(request, quantity=quantity)
        self._inspect_full(receipt, quantity=quantity)
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal(amount)
        )
        request.refresh_from_db()
        settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount=amount,
        )
        request.refresh_from_db()
        return order, request

    def test_create_logs_single_create_audit(self):
        order, item = self._make_delivered_order()

        request = self._create_request(order, item)

        logs = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            entity_id=str(request.pk),
        )
        self.assertEqual(logs.count(), 1)

        log = logs.get()
        self.assertEqual(log.action, AuditLog.Action.CREATE)
        self.assertEqual(log.actor, self.customer)
        self.assertIn(request.reference_number, log.summary)
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_review_approved_logs_status_change(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)

        self._approve(request)

        logs = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            entity_id=str(request.pk),
            action=AuditLog.Action.STATUS_CHANGE,
        )
        self.assertEqual(logs.count(), 1)

        log = logs.get()
        self.assertEqual(log.actor, self.owner)
        self.assertIn("decision=approved", log.summary)

    def test_review_rejected_logs_status_change(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)

        review_return_request(
            reviewer=self.owner,
            return_request_id=request.pk,
            decision="rejected",
        )

        logs = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            entity_id=str(request.pk),
            action=AuditLog.Action.STATUS_CHANGE,
        )
        self.assertEqual(logs.count(), 1)
        self.assertIn("decision=rejected", logs.get().summary)

    def test_receive_logs_create_receipt(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)

        receipt = self._receive(request)

        logs = AuditLog.objects.filter(
            entity="returns.ReturnReceipt",
            entity_id=str(receipt.pk),
        )
        self.assertEqual(logs.count(), 1)

        log = logs.get()
        self.assertEqual(log.action, AuditLog.Action.CREATE)
        self.assertEqual(log.actor, self.staff)
        self.assertIn(request.reference_number, log.summary)

    def test_inspection_logs_create_and_order_status_change(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        receipt = self._receive(request)

        inspection = self._inspect_full(receipt, quantity=10)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.RETURNED)

        insp_logs = AuditLog.objects.filter(
            entity="returns.ReturnInspection",
            entity_id=str(inspection.pk),
        )
        self.assertEqual(insp_logs.count(), 1)
        self.assertEqual(insp_logs.get().action, AuditLog.Action.CREATE)
        self.assertEqual(insp_logs.get().actor, self.staff)

        order_logs = AuditLog.objects.filter(
            entity="orders.Order",
            entity_id=str(order.pk),
            action=AuditLog.Action.STATUS_CHANGE,
        )
        self.assertEqual(order_logs.count(), 1)

        log = order_logs.get()
        self.assertEqual(log.actor, self.staff)
        self.assertIn("from=delivered", log.summary)
        self.assertIn("to=returned", log.summary)

    def test_inspection_no_order_status_change_when_unchanged(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        receipt_item = receipt.items.first()

        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt_item.pk,
                "inspected_quantity": 4,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PARTIALLY_RETURNED)

        AuditLog.objects.all().delete()

        inspection2 = record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt_item.pk,
                "inspected_quantity": 3,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PARTIALLY_RETURNED)

        self.assertEqual(
            AuditLog.objects.filter(
                entity="orders.Order",
                action=AuditLog.Action.STATUS_CHANGE,
            ).count(),
            0,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                entity="returns.ReturnInspection",
                entity_id=str(inspection2.pk),
            ).count(),
            1,
        )

    def test_settle_partial_logs_refund_only(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal("100.00")
        )
        request.refresh_from_db()

        before = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()

        refund = settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="40.00",
        )

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.APPROVED)

        refund_logs = AuditLog.objects.filter(
            entity="returns.Refund",
            entity_id=str(refund.pk),
            action=AuditLog.Action.REFUND,
        )
        self.assertEqual(refund_logs.count(), 1)
        self.assertEqual(refund_logs.get().actor, self.staff)
        self.assertNotIn("40", refund_logs.get().summary)

        after = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()
        self.assertEqual(after, before)

    def test_settle_full_logs_refund_and_status_change(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal("100.00")
        )
        request.refresh_from_db()

        before = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()

        refund = settle_refund(
            actor=self.staff,
            return_request_id=request.pk,
            amount="100.00",
        )

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.REFUNDED)

        self.assertEqual(
            AuditLog.objects.filter(
                entity="returns.Refund",
                entity_id=str(refund.pk),
                action=AuditLog.Action.REFUND,
            ).count(),
            1,
        )

        after = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()
        self.assertEqual(after, before + 1)

        log = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).latest("created_at", "pk")
        self.assertIn("to=refunded", log.summary)

    def test_close_logs_status_change(self):
        order, request = self._full_refunded_request()
        self.assertEqual(request.status, ReturnRequest.Status.REFUNDED)

        before = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()

        close_return_request(
            actor=self.owner,
            return_request_id=request.pk,
        )

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.CLOSED)

        after = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).count()
        self.assertEqual(after, before + 1)

        log = AuditLog.objects.filter(
            entity="returns.ReturnRequest",
            action=AuditLog.Action.STATUS_CHANGE,
            entity_id=str(request.pk),
        ).latest("created_at", "pk")
        self.assertEqual(log.actor, self.owner)
        self.assertIn("to=closed", log.summary)

    def test_close_idempotent_creates_no_audit(self):
        order, request = self._full_refunded_request()

        close_return_request(
            actor=self.owner,
            return_request_id=request.pk,
        )
        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.CLOSED)

        before = AuditLog.objects.count()

        close_return_request(
            actor=self.owner,
            return_request_id=request.pk,
        )

        self.assertEqual(AuditLog.objects.count(), before)

    def test_audit_failure_rolls_back_create(self):
        order, item = self._make_delivered_order()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                create_return_request(
                    customer=self.customer,
                    order_id=order.pk,
                    items=[{"order_item_id": item.pk, "quantity": 10}],
                )

        self.assertEqual(ReturnRequest.objects.count(), 0)
        self.assertEqual(ReturnItem.objects.count(), 0)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_audit_failure_rolls_back_review(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                review_return_request(
                    reviewer=self.owner,
                    return_request_id=request.pk,
                    decision="approved",
                    items=[{
                        "return_item_id": request.items.first().pk,
                        "approved_quantity": 10,
                    }],
                )

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.REQUESTED)
        self.assertEqual(
            request.owner_decision,
            ReturnRequest.OwnerDecision.PENDING,
        )
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_audit_failure_rolls_back_settle(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        ReturnRequest.objects.filter(pk=request.pk).update(
            approved_amount=Decimal("100.00")
        )
        request.refresh_from_db()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                settle_refund(
                    actor=self.staff,
                    return_request_id=request.pk,
                    amount="100.00",
                )

        request.refresh_from_db()
        self.assertEqual(request.status, ReturnRequest.Status.APPROVED)
        self.assertEqual(Refund.objects.count(), 0)

    def test_rejected_create_creates_no_audit(self):
        order, item = self._make_delivered_order()
        Order.objects.filter(pk=order.pk).update(
            status=Order.Status.PENDING
        )
        order.refresh_from_db()

        with self.assertRaises(ValidationError):
            create_return_request(
                customer=self.customer,
                order_id=order.pk,
                items=[{"order_item_id": item.pk, "quantity": 10}],
            )

        self.assertEqual(AuditLog.objects.count(), 0)
        self.assertEqual(ReturnRequest.objects.count(), 0)

    def test_apply_restock_creates_single_inventory_audit(self):
        order, item = self._make_delivered_order()
        request = self._create_request(order, item)
        self._approve(request)
        receipt = self._receive(request)
        inspection = self._inspect_full(receipt, quantity=10, restock=10)
        inspection_item = ReturnInspectionItem.objects.get(
            inspection=inspection
        )

        AuditLog.objects.all().delete()

        result = apply_restock(
            actor=self.owner,
            inspection_item_ids=[inspection_item.pk],
        )

        self.assertEqual(len(result["restocked"]), 1)
        self.assertEqual(AuditLog.objects.count(), 1)

        log = AuditLog.objects.get()
        self.assertEqual(log.entity, "inventory.StockMovement")
        self.assertEqual(log.action, AuditLog.Action.RESTOCK)
        self.assertEqual(log.actor, self.owner)
        self.assertEqual(
            AuditLog.objects.filter(
                entity__startswith="returns."
            ).count(),
            0,
        )


class ReturnsViewsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ret-view-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="ret-view-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer_a = User.objects.create_user(
            email="ret-view-a@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.customer_b = User.objects.create_user(
            email="ret-view-b@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.zone = DeliveryZone.objects.create(
            name="Ret View Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )
        category = Category.objects.create(
            name="Ret View Category",
            slug="ret-view-category",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Ret View Product",
            slug="ret-view-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

    def _make_order(self, customer, status=Order.Status.DELIVERED, quantity=10):
        order = Order.objects.create(
            order_number=f"RET-VIEW-{uuid4().hex[:8].upper()}",
            customer=customer,
            delivery_zone=self.zone,
            recipient_name="Ret View Recipient",
            phone="01000000000",
            address_details="Ret View Address",
            subtotal=Decimal("1000.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("1020.00"),
            status=status,
        )
        item = OrderItem.objects.create(
            order=order,
            product_name=self.product.name,
            option_name=self.variant.option_name,
            quantity_value=self.variant.quantity_value,
            variant=self.variant,
            unit=self.variant.unit,
            quantity=Decimal(quantity),
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00") * Decimal(quantity),
        )
        return order, item

    def _make_request(self, customer, order, item, quantity=10):
        return create_return_request(
            customer=customer,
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

    def test_list_requires_login(self):
        response = self.client.get(reverse("returns:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_manage_list_requires_login(self):
        response = self.client.get(reverse("returns:manage_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_customer_cannot_access_manage_list(self):
        self.client.force_login(self.customer_a)
        response = self.client.get(reverse("returns:manage_list"))
        self.assertEqual(response.status_code, 403)

    def test_customer_list_scoped_to_own(self):
        order_a, item_a = self._make_order(self.customer_a)
        self._make_request(self.customer_a, order_a, item_a)
        order_b, item_b = self._make_order(self.customer_b)
        self._make_request(self.customer_b, order_b, item_b)

        self.client.force_login(self.customer_a)

        with patch("returns.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(reverse("returns:list"))

        self.assertEqual(response.status_code, 200)
        context = mock_render.call_args.args[2]
        requests = list(context["return_requests"])
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].customer_id, self.customer_a.pk)

    def test_customer_cannot_view_other_return_detail(self):
        order_b, item_b = self._make_order(self.customer_b)
        request_b = self._make_request(self.customer_b, order_b, item_b)

        self.client.force_login(self.customer_a)
        response = self.client.get(
            reverse(
                "returns:detail",
                kwargs={"return_request_id": request_b.pk},
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_customer_create_other_order_rejected(self):
        order_b, item_b = self._make_order(self.customer_b)

        self.client.force_login(self.customer_a)
        response = self.client.post(
            reverse("returns:create"),
            {
                "order_id": order_b.pk,
                "order_item_id": [item_b.pk],
                "quantity": ["10"],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(ReturnRequest.objects.count(), 0)

    def test_create_non_delivered_rejected(self):
        order_a, item_a = self._make_order(
            self.customer_a,
            status=Order.Status.PENDING,
        )

        self.client.force_login(self.customer_a)
        response = self.client.post(
            reverse("returns:create"),
            {
                "order_id": order_a.pk,
                "order_item_id": [item_a.pk],
                "quantity": ["10"],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(ReturnRequest.objects.count(), 0)

    def test_unauthenticated_cannot_review(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)

        response = self.client.post(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request_a.pk},
            ),
            {"decision": "approved"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REQUESTED)

    def test_customer_cannot_review(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)

        self.client.force_login(self.customer_a)
        response = self.client.post(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request_a.pk},
            ),
            {
                "decision": "approved",
                "return_item_id": [request_a.items.first().pk],
                "approved_quantity": ["10"],
            },
        )

        self.assertEqual(response.status_code, 403)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REQUESTED)

    def test_owner_can_review(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request_a.pk},
            ),
            {
                "decision": "approved",
                "return_item_id": [request_a.items.first().pk],
                "approved_quantity": ["10"],
            },
        )

        self.assertEqual(response.status_code, 302)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.APPROVED)

    def test_get_does_not_mutate(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)

        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request_a.pk},
            )
        )

        self.assertEqual(response.status_code, 405)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REQUESTED)

    def test_invalid_post_no_change(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request_a.pk},
            ),
            {
                "decision": "approved",
                "return_item_id": [request_a.items.first().pk],
                "approved_quantity": ["999"],
            },
        )

        self.assertEqual(response.status_code, 302)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REQUESTED)

    def test_staff_can_receive(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)
        self._approve(request_a)

        self.client.force_login(self.staff)
        response = self.client.post(
            reverse(
                "returns:receive",
                kwargs={"return_request_id": request_a.pk},
            ),
            {
                "return_item_id": [request_a.items.first().pk],
                "quantity": ["10"],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ReturnReceipt.objects.filter(
                return_request=request_a
            ).count(),
            1,
        )

    def test_staff_can_inspect(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)
        self._approve(request_a)
        receipt = self._receive(request_a)
        receipt_item = receipt.items.first()

        self.client.force_login(self.staff)
        response = self.client.post(
            reverse(
                "returns:inspect",
                kwargs={"receipt_id": receipt.pk},
            ),
            {
                "receipt_item_id": [receipt_item.pk],
                "inspected_quantity": ["10"],
                "damaged_quantity": ["0"],
                "restock_eligible_quantity": ["0"],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            ReturnInspection.objects.filter(receipt=receipt).count(),
            1,
        )

    def test_owner_can_settle_full(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)
        self._approve(request_a)
        ReturnRequest.objects.filter(pk=request_a.pk).update(
            approved_amount=Decimal("100.00")
        )
        request_a.refresh_from_db()

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "returns:settle",
                kwargs={"return_request_id": request_a.pk},
            ),
            {"amount": "100.00"},
        )

        self.assertEqual(response.status_code, 302)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REFUNDED)

    def test_owner_can_close(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)
        self._approve(request_a)
        receipt = self._receive(request_a)
        receipt_item = receipt.items.first()
        record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt_item.pk,
                "inspected_quantity": 10,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 0,
            }],
        )
        ReturnRequest.objects.filter(pk=request_a.pk).update(
            approved_amount=Decimal("100.00")
        )
        request_a.refresh_from_db()
        settle_refund(
            actor=self.staff,
            return_request_id=request_a.pk,
            amount="100.00",
        )
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.REFUNDED)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "returns:close",
                kwargs={"return_request_id": request_a.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        request_a.refresh_from_db()
        self.assertEqual(request_a.status, ReturnRequest.Status.CLOSED)

    def test_restock_calls_service_with_correct_inputs(self):
        order_a, item_a = self._make_order(self.customer_a)
        request_a = self._make_request(self.customer_a, order_a, item_a)
        self._approve(request_a)
        receipt = self._receive(request_a)
        inspection = record_inspection(
            inspector=self.staff,
            receipt_id=receipt.pk,
            items=[{
                "receipt_item_id": receipt.items.first().pk,
                "inspected_quantity": 10,
                "damaged_quantity": 0,
                "restock_eligible_quantity": 10,
            }],
        )
        inspection_item = ReturnInspectionItem.objects.get(
            inspection=inspection
        )

        self.client.force_login(self.owner)
        with patch("returns.views.apply_restock") as mock_restock:
            response = self.client.post(
                reverse("returns:restock"),
                {"inspection_item_ids": [inspection_item.pk]},
            )

        self.assertEqual(response.status_code, 302)
        mock_restock.assert_called_once()
        _, kwargs = mock_restock.call_args
        self.assertEqual(kwargs["actor"], self.owner)
        self.assertEqual(
            kwargs["inspection_item_ids"],
            [str(inspection_item.pk)],
        )

    def test_owner_can_access_manage_list(self):
        order_a, item_a = self._make_order(self.customer_a)
        self._make_request(self.customer_a, order_a, item_a)

        self.client.force_login(self.owner)
        with patch("returns.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(reverse("returns:manage_list"))

        self.assertEqual(response.status_code, 200)
        context = mock_render.call_args.args[2]
        self.assertEqual(len(list(context["return_requests"])), 1)

    def test_customer_can_create_return_successfully(self):
        order, item = self._make_order(self.customer_a)

        self.client.force_login(self.customer_a)
        response = self.client.post(
            reverse("returns:create"),
            {
                "order_id": order.pk,
                "order_item_id": [item.pk],
                "quantity": ["10"],
                "general_reason": "damaged",
                "description": "broken",
            },
        )

        request = ReturnRequest.objects.get(customer=self.customer_a)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse(
                "returns:detail",
                kwargs={"return_request_id": request.pk},
            ),
        )
        self.assertEqual(request.order_id, order.pk)
        self.assertEqual(request.status, ReturnRequest.Status.REQUESTED)
        self.assertEqual(request.items.count(), 1)

        return_item = request.items.get()
        self.assertEqual(return_item.order_item_id, item.pk)
        self.assertEqual(return_item.requested_quantity, Decimal("10"))

    def test_owner_can_reject_return_without_item_payload(self):
        order, item = self._make_order(self.customer_a)
        request = self._make_request(self.customer_a, order, item)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "returns:review",
                kwargs={"return_request_id": request.pk},
            ),
            {"decision": "rejected"},
        )

        request.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(request.status, ReturnRequest.Status.REJECTED)
        self.assertEqual(
            request.owner_decision,
            ReturnRequest.OwnerDecision.REJECTED,
        )

        return_item = request.items.get()
        self.assertEqual(
            return_item.approved_quantity,
            Decimal("0.000"),
        )
        self.assertEqual(ReturnReceipt.objects.count(), 0)
        self.assertEqual(Refund.objects.count(), 0)

    def test_customer_can_view_own_return_detail(self):
        order, item = self._make_order(self.customer_a)
        request = self._make_request(self.customer_a, order, item)

        self.client.force_login(self.customer_a)
        with patch("returns.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(
                reverse(
                    "returns:detail",
                    kwargs={"return_request_id": request.pk},
                )
            )

        self.assertEqual(response.status_code, 200)
        context = mock_render.call_args.args[2]
        self.assertEqual(context["return_request"].pk, request.pk)
