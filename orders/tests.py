from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from inventory.models import Inventory
from accounts.models import CustomerProfile, UserRole
from cart.models import Cart, CartItem
from catalog.models import Category, Product, ProductVariant
from customers.models import Address
from delivery.models import DeliveryZone
from orders.models import (
    Order,
    OrderItem,
    OrderSequence,
    OrderStatusHistory,
)
from orders.services import (
    cancel_order_by_customer,
    checkout,
    transition_order_status,
)
from audit.models import AuditLog


User = get_user_model()


class CheckoutTransactionTests(TransactionTestCase):

    def setUp(self):
        self.customer = User.objects.create_user(
            email="checkout-test@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Checkout Test Customer",
            phone="01000000000",
        )

        self.zone = DeliveryZone.objects.create(
            name="Checkout Test Zone",
            delivery_fee="25.00",
            minimum_order="50.00",
            estimated_delivery_minutes=45,
        )

        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Test Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Test Address",
            is_default=True,
            is_active=True,
        )

        self.category = Category.objects.create(
            name="Test Category",
            slug="checkout-test-category",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="Test Product",
            slug="checkout-test-product",
            category=self.category,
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

        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("1000.000"),
        )

        self.cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        self.cart_item = CartItem.objects.create(
            cart=self.cart,
            variant=self.variant,
            quantity=1,
        )

    def test_checkout_rolls_back_all_database_changes_when_history_creation_fails(self):
        orders_before = Order.objects.count()
        items_before = OrderItem.objects.count()
        history_before = OrderStatusHistory.objects.count()
        sequences_before = OrderSequence.objects.count()

        cart_items_before = list(
            CartItem.objects.filter(cart=self.cart).values_list(
                "pk",
                "quantity",
            )
        )

        with patch(
            "orders.services.OrderStatusHistory.objects.create",
            side_effect=RuntimeError("SIMULATED_HISTORY_FAILURE"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "SIMULATED_HISTORY_FAILURE",
            ):
                checkout(
                    user=self.customer,
                    address_id=self.address.pk,
                )

        self.cart.refresh_from_db()

        self.assertEqual(Order.objects.count(), orders_before)
        self.assertEqual(OrderItem.objects.count(), items_before)
        self.assertEqual(
            OrderStatusHistory.objects.count(),
            history_before,
        )
        self.assertEqual(
            OrderSequence.objects.count(),
            sequences_before,
        )

        self.assertEqual(
            self.cart.status,
            Cart.Status.ACTIVE,
        )

        self.assertEqual(
            list(
                CartItem.objects.filter(
                    cart=self.cart
                ).values_list("pk", "quantity")
            ),
            cart_items_before,
        )

    def test_checkout_creates_order_with_snapshots_and_converts_cart(self):
        order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        order.refresh_from_db()
        self.cart.refresh_from_db()

        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(
            order.payment_method,
            Order.PaymentMethod.CASH_ON_DELIVERY,
        )

        self.assertEqual(order.subtotal, Decimal("100.00"))
        self.assertEqual(order.delivery_fee, Decimal("25.00"))
        self.assertEqual(order.grand_total, Decimal("125.00"))
        self.assertEqual(order.discount_total, Decimal("0.00"))

        self.assertEqual(
            order.customer_name,
            "Checkout Test Customer",
        )
        self.assertEqual(
            order.recipient_name,
            "Test Recipient",
        )
        self.assertEqual(
            order.address_details,
            "Test Address",
        )
        self.assertEqual(
            order.delivery_zone_name,
            "Checkout Test Zone",
        )

        item = OrderItem.objects.get(order=order)

        self.assertEqual(item.product_name, "Test Product")
        self.assertEqual(item.option_name, "1 Kilogram")
        self.assertEqual(item.unit_price, Decimal("100.00"))
        self.assertEqual(item.cost_price, Decimal("70.00"))
        self.assertEqual(item.quantity, 1)
        self.assertEqual(item.discount_amount, Decimal("0.00"))
        self.assertEqual(item.line_total, Decimal("100.00"))

        history = OrderStatusHistory.objects.get(order=order)

        self.assertIsNone(history.previous_status)
        self.assertEqual(history.new_status, Order.Status.PENDING)
        self.assertEqual(history.performed_by, self.customer)

        self.assertEqual(
            self.cart.status,
            Cart.Status.CONVERTED,
        )
        self.assertTrue(
            CartItem.objects.filter(
                cart=self.cart,
                pk=self.cart_item.pk,
                quantity=1,
            ).exists()
        )
        
        
        
        
    def test_checkout_preserves_decimal_weight_and_calculates_total(self):
        self.cart_item.quantity = Decimal("0.750")
        self.cart_item.save(update_fields=["quantity"])

        order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        item = OrderItem.objects.get(order=order)

        self.assertEqual(item.quantity, Decimal("0.750"))
        self.assertEqual(item.unit, "kg")
        self.assertEqual(item.unit_price, Decimal("100.00"))
        self.assertEqual(item.line_total, Decimal("75.00"))

        self.assertEqual(order.subtotal, Decimal("75.00"))
        self.assertEqual(order.grand_total, Decimal("100.00"))

    def test_checkout_rounds_line_total_using_half_up(self):
        self.variant.sale_price = Decimal("100.01")
        self.variant.save(update_fields=["sale_price"])

        self.cart_item.quantity = Decimal("0.500")
        self.cart_item.save(update_fields=["quantity"])

        order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        item = OrderItem.objects.get(order=order)

        # 100.01 × 0.500 = 50.005 → 50.01
        self.assertEqual(item.line_total, Decimal("50.01"))
        self.assertEqual(order.subtotal, Decimal("50.01"))
        self.assertEqual(order.grand_total, Decimal("75.01"))
        
        
        
        
    def test_checkout_saves_sufficient_stock_snapshot_without_warning(self):
        inventory = Inventory.objects.get(variant=self.variant)
        inventory.quantity = Decimal("5.000")
        inventory.low_stock_threshold = Decimal("1.000")
        inventory.save(update_fields=["quantity", "low_stock_threshold"])

        order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        item = OrderItem.objects.get(order=order)

        self.assertEqual(
            item.stock_quantity_at_order,
            Decimal("5.000"),
        )
        self.assertFalse(item.stock_warning)

        inventory.refresh_from_db()
        self.assertEqual(inventory.quantity, Decimal("5.000"))

    def test_checkout_rejects_insufficient_stock(self):
        inventory = Inventory.objects.get(variant=self.variant)
        inventory.quantity = Decimal("0.500")
        inventory.low_stock_threshold = Decimal("1.000")
        inventory.save(update_fields=["quantity", "low_stock_threshold"])

        self.cart_item.quantity = Decimal("0.750")
        self.cart_item.save(update_fields=["quantity"])

        orders_before = Order.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)

    def test_checkout_rejects_without_inventory(self):
        Inventory.objects.filter(variant=self.variant).delete()

        orders_before = Order.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)

    def test_checkout_rejects_excess_without_order_or_reservation(self):
        inventory = Inventory.objects.get(variant=self.variant)
        inventory.quantity = Decimal("5.000")
        inventory.save(update_fields=["quantity"])

        self.cart_item.quantity = Decimal("7")
        self.cart_item.save(update_fields=["quantity"])

        orders_before = Order.objects.count()
        items_before = OrderItem.objects.count()

        with self.assertRaises(ValidationError) as ctx:
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)
        self.assertEqual(OrderItem.objects.count(), items_before)

        inventory.refresh_from_db()
        self.assertEqual(inventory.reserved_quantity, Decimal("0.000"))

        message = " ".join(ctx.exception.messages)
        self.assertIn("أكبر من المتاح", message)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)
        
        
    def test_checkout_rejects_order_below_delivery_zone_minimum(self):
        self.variant.sale_price = Decimal("40.00")
        self.variant.save(update_fields=["sale_price"])

        orders_before = Order.objects.count()
        sequences_before = OrderSequence.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.cart.refresh_from_db()

        self.assertEqual(Order.objects.count(), orders_before)
        self.assertEqual(OrderSequence.objects.count(), sequences_before)

        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            CartItem.objects.filter(
                pk=self.cart_item.pk,
                cart=self.cart,
                quantity=1,
            ).exists()
        )
        
        
        
        
    def test_checkout_uses_current_variant_price(self):
        self.variant.sale_price = Decimal("125.00")
        self.variant.save(update_fields=["sale_price"])

        order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        item = OrderItem.objects.get(order=order)

        self.assertEqual(order.subtotal, Decimal("125.00"))
        self.assertEqual(order.delivery_fee, Decimal("25.00"))
        self.assertEqual(order.grand_total, Decimal("150.00"))

        self.assertEqual(item.unit_price, Decimal("125.00"))
        self.assertEqual(item.line_total, Decimal("125.00"))
        
        
        
        
    def test_checkout_rejects_inactive_address(self):
        self.address.is_active = False
        self.address.save(update_fields=["is_active"])

        orders_before = Order.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            CartItem.objects.filter(
                pk=self.cart_item.pk,
                cart=self.cart,
            ).exists()
        )
        
        
        
    def test_checkout_rejects_address_owned_by_another_customer(self):
        another_customer = User.objects.create_user(
            email="another-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        another_address = Address.objects.create(
            user=another_customer,
            recipient_name="Another Recipient",
            phone="01011111111",
            delivery_zone=self.zone,
            address_details="Another Customer Address",
            is_active=True,
        )

        orders_before = Order.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=another_address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)
        
        
        
        
    def test_checkout_rejects_inactive_delivery_zone(self):
        self.zone.is_active = False
        self.zone.save(update_fields=["is_active"])

        orders_before = Order.objects.count()

        with self.assertRaises(ValidationError):
            checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(Order.objects.count(), orders_before)

        self.cart.refresh_from_db()
        self.assertEqual(self.cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            CartItem.objects.filter(
                pk=self.cart_item.pk,
                cart=self.cart,
            ).exists()
        )
        
        
        
class OrderStatusTransitionTests(TransactionTestCase):

    def setUp(self):
        self.customer = User.objects.create_user(
            email="status-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Status Test Customer",
        )

        self.owner = User.objects.create_user(
            email="status-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="status-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.zone = DeliveryZone.objects.create(
            name="Status Test Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )

        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Status Test Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Status Test Address",
            is_active=True,
        )

        category = Category.objects.create(
            name="Status Test Category",
            slug="status-test-category",
            is_active=True,
        )

        product = Product.objects.create(
            name="Status Test Product",
            slug="status-test-product",
            category=category,
            is_active=True,
        )

        variant = ProductVariant.objects.create(
            product=product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

        Inventory.objects.create(
            variant=variant,
            quantity=Decimal("1000.000"),
        )

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=variant,
            quantity=1,
        )

        self.order = checkout(
            user=self.customer,
            address_id=self.address.pk,
        )
        
        
        
        
    def test_staff_can_confirm_pending_order(self):
        updated_order = transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CONFIRMED,
            performed_by=self.staff,
            reason="تمت مراجعة الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CONFIRMED,
        )

        self.assertEqual(
            updated_order.pk,
            self.order.pk,
        )

        history = OrderStatusHistory.objects.filter(
            order=self.order,
        ).latest("created_at", "pk")

        self.assertEqual(
            history.previous_status,
            Order.Status.PENDING,
        )
        self.assertEqual(
            history.new_status,
            Order.Status.CONFIRMED,
        )
        self.assertEqual(history.performed_by, self.staff)
        self.assertEqual(history.reason, "تمت مراجعة الطلب")
        
        
        
        
        
    def test_store_owner_can_confirm_pending_order(self):
        transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CONFIRMED,
            performed_by=self.owner,
            reason="موافقة مالك المتجر",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CONFIRMED,
        )

        history = OrderStatusHistory.objects.filter(
            order=self.order,
        ).latest("created_at", "pk")

        self.assertEqual(history.performed_by, self.owner)
        self.assertEqual(
            history.new_status,
            Order.Status.CONFIRMED,
        )
        
        
        
        
    def test_customer_cannot_change_order_status(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(PermissionDenied):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.CONFIRMED,
                performed_by=self.customer,
                reason="Unauthorized attempt",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
    def test_platform_developer_cannot_change_order_status(self):
        developer = User.objects.create_user(
            email="status-developer@example.com",
            password="TestPass123!",
            role=UserRole.PLATFORM_DEVELOPER,
        )

        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(PermissionDenied):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.CONFIRMED,
                performed_by=developer,
                reason="Unauthorized attempt",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
        
        
    def test_rejects_invalid_status_transition(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.staff,
                reason="Invalid transition",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
    def test_status_update_rolls_back_when_history_creation_fails(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with patch(
            "orders.services.OrderStatusHistory.objects.create",
            side_effect=RuntimeError("SIMULATED_HISTORY_FAILURE"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "SIMULATED_HISTORY_FAILURE",
            ):
                transition_order_status(
                    order_id=self.order.pk,
                    new_status=Order.Status.CONFIRMED,
                    performed_by=self.staff,
                    reason="Test rollback",
                )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
        
    def test_order_can_follow_complete_delivery_lifecycle(self):
        transitions = [
            Order.Status.CONFIRMED,
            Order.Status.PREPARING,
            Order.Status.READY,
            Order.Status.OUT_FOR_DELIVERY,
            Order.Status.DELIVERED,
        ]

        expected_previous = Order.Status.PENDING

        for new_status in transitions:
            transition_order_status(
                order_id=self.order.pk,
                new_status=new_status,
                performed_by=self.staff,
                reason=f"Transition to {new_status}",
            )

            history = OrderStatusHistory.objects.filter(
                order=self.order,
                new_status=new_status,
            ).latest("created_at", "pk")

            self.assertEqual(
                history.previous_status,
                expected_previous,
            )
            self.assertEqual(history.new_status, new_status)
            self.assertEqual(history.performed_by, self.staff)

            expected_previous = new_status

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.DELIVERED,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            6,
        )
        
        
        
        
        
    def test_cancelled_order_cannot_be_reactivated(self):
        transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.staff,
            reason="إلغاء الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.CONFIRMED,
                performed_by=self.staff,
                reason="محاولة إعادة التفعيل",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
    def test_rejects_transition_to_same_status(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.PENDING,
                performed_by=self.staff,
                reason="Same status attempt",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
        
    def test_rejected_order_cannot_be_reactivated(self):
        transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.REJECTED,
            performed_by=self.staff,
            reason="المنتج غير متاح",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.REJECTED,
        )

        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=self.order.pk,
                new_status=Order.Status.CONFIRMED,
                performed_by=self.staff,
                reason="محاولة إعادة التفعيل",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.REJECTED,
        )

        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )
        
        
        
        
    def test_rejects_nonexistent_order(self):
        history_before = OrderStatusHistory.objects.count()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=self.order.pk + 99999,
                new_status=Order.Status.CONFIRMED,
                performed_by=self.staff,
                reason="Test nonexistent order",
            )

        self.assertEqual(
            OrderStatusHistory.objects.count(),
            history_before,
        )

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )
        
        

    def _advance_order(self, statuses):
        for status in statuses:
            transition_order_status(
                order_id=self.order.pk,
                new_status=status,
                performed_by=self.staff,
                reason=f"Advance to {status}",
            )

    def test_customer_can_cancel_own_pending_order(self):
        updated_order = cancel_order_by_customer(
            order_id=self.order.pk,
            customer=self.customer,
            reason="تعديل الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )
        self.assertEqual(updated_order.pk, self.order.pk)
        self.assertTrue(
            Order.objects.filter(pk=self.order.pk).exists()
        )

    def test_customer_can_cancel_own_confirmed_order(self):
        self._advance_order([Order.Status.CONFIRMED])

        cancel_order_by_customer(
            order_id=self.order.pk,
            customer=self.customer,
            reason="تعديل الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

    def test_customer_can_cancel_own_preparing_order(self):
        self._advance_order(
            [Order.Status.CONFIRMED, Order.Status.PREPARING]
        )

        cancel_order_by_customer(
            order_id=self.order.pk,
            customer=self.customer,
            reason="تعديل الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

    def test_customer_can_cancel_own_ready_order(self):
        self._advance_order(
            [
                Order.Status.CONFIRMED,
                Order.Status.PREPARING,
                Order.Status.READY,
            ]
        )

        cancel_order_by_customer(
            order_id=self.order.pk,
            customer=self.customer,
            reason="تعديل الطلب",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

    def test_customer_cannot_cancel_another_customers_order(self):
        other_customer = User.objects.create_user(
            email="cancel-other@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        CustomerProfile.objects.create(
            user=other_customer,
            display_name="Other Customer",
        )

        other_address = Address.objects.create(
            user=other_customer,
            recipient_name="Other Recipient",
            phone="01011111111",
            delivery_zone=self.zone,
            address_details="Other Customer Address",
            is_active=True,
        )

        other_cart = Cart.objects.create(
            user=other_customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=other_cart,
            variant=self.order.items.first().variant,
            quantity=1,
        )

        other_order = checkout(
            user=other_customer,
            address_id=other_address.pk,
        )

        history_before = OrderStatusHistory.objects.filter(
            order=other_order,
        ).count()

        with self.assertRaises(ValidationError):
            cancel_order_by_customer(
                order_id=other_order.pk,
                customer=self.customer,
                reason="محاولة غير مصرحة",
            )

        other_order.refresh_from_db()

        self.assertEqual(
            other_order.status,
            Order.Status.PENDING,
        )
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=other_order,
            ).count(),
            history_before,
        )

    def test_customer_cannot_cancel_out_for_delivery_order(self):
        self._advance_order(
            [
                Order.Status.CONFIRMED,
                Order.Status.PREPARING,
                Order.Status.READY,
                Order.Status.OUT_FOR_DELIVERY,
            ]
        )

        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with self.assertRaises(ValidationError):
            cancel_order_by_customer(
                order_id=self.order.pk,
                customer=self.customer,
                reason="محاولة غير مصرحة",
            )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.OUT_FOR_DELIVERY,
        )
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )

    def test_customer_cannot_cancel_terminal_status_orders(self):
        terminal_paths = {
            Order.Status.DELIVERED: [
                Order.Status.CONFIRMED,
                Order.Status.PREPARING,
                Order.Status.READY,
                Order.Status.OUT_FOR_DELIVERY,
                Order.Status.DELIVERED,
            ],
            Order.Status.REJECTED: [Order.Status.REJECTED],
            Order.Status.CANCELLED: [Order.Status.CANCELLED],
        }

        for target_status, path in terminal_paths.items():
            with self.subTest(status=target_status):
                Order.objects.filter(pk=self.order.pk).update(
                    status=Order.Status.PENDING
                )
                self.order.refresh_from_db()

                self._advance_order(path)

                history_before = OrderStatusHistory.objects.filter(
                    order=self.order,
                ).count()

                with self.assertRaises(ValidationError):
                    cancel_order_by_customer(
                        order_id=self.order.pk,
                        customer=self.customer,
                        reason="محاولة غير مصرحة",
                    )

                self.order.refresh_from_db()

                self.assertEqual(
                    self.order.status,
                    target_status,
                )
                self.assertEqual(
                    OrderStatusHistory.objects.filter(
                        order=self.order,
                    ).count(),
                    history_before,
                )

    def test_non_customer_roles_cannot_use_customer_cancellation(self):
        developer = User.objects.create_user(
            email="cancel-developer@example.com",
            password="TestPass123!",
            role=UserRole.PLATFORM_DEVELOPER,
        )

        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        for actor in (self.owner, self.staff, developer):
            with self.subTest(actor=actor.role):
                with self.assertRaises(PermissionDenied):
                    cancel_order_by_customer(
                        order_id=self.order.pk,
                        customer=actor,
                        reason="محاولة غير مصرحة",
                    )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )

    def test_customer_cancellation_records_correct_history(self):
        self._advance_order([Order.Status.CONFIRMED])

        cancel_order_by_customer(
            order_id=self.order.pk,
            customer=self.customer,
            reason="سبب الإلغاء",
        )

        history = OrderStatusHistory.objects.filter(
            order=self.order,
        ).latest("created_at", "pk")

        self.assertEqual(
            history.previous_status,
            Order.Status.CONFIRMED,
        )
        self.assertEqual(
            history.new_status,
            Order.Status.CANCELLED,
        )
        self.assertEqual(history.performed_by, self.customer)
        self.assertEqual(history.reason, "سبب الإلغاء")

    def test_customer_cancellation_rolls_back_when_history_creation_fails(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        with patch(
            "orders.services.OrderStatusHistory.objects.create",
            side_effect=RuntimeError("SIMULATED_HISTORY_FAILURE"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "SIMULATED_HISTORY_FAILURE",
            ):
                cancel_order_by_customer(
                    order_id=self.order.pk,
                    customer=self.customer,
                    reason="سبب الإلغاء",
                )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )

    def test_staff_can_cancel_eligible_order_with_reason(self):
        updated_order = transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.staff,
            reason="إلغاء من الموظف",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )
        self.assertEqual(updated_order.pk, self.order.pk)

        history = OrderStatusHistory.objects.filter(
            order=self.order,
        ).latest("created_at", "pk")

        self.assertEqual(history.previous_status, Order.Status.PENDING)
        self.assertEqual(history.new_status, Order.Status.CANCELLED)
        self.assertEqual(history.performed_by, self.staff)
        self.assertEqual(history.reason, "إلغاء من الموظف")

    def test_store_owner_can_cancel_eligible_order_with_reason(self):
        updated_order = transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.owner,
            reason="إلغاء من مالك المتجر",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )
        self.assertEqual(updated_order.pk, self.order.pk)

        history = OrderStatusHistory.objects.filter(
            order=self.order,
        ).latest("created_at", "pk")

        self.assertEqual(history.previous_status, Order.Status.PENDING)
        self.assertEqual(history.new_status, Order.Status.CANCELLED)
        self.assertEqual(history.performed_by, self.owner)
        self.assertEqual(history.reason, "إلغاء من مالك المتجر")

    def test_staff_and_owner_cannot_cancel_with_empty_reason(self):
        history_before = OrderStatusHistory.objects.filter(
            order=self.order,
        ).count()

        for actor in (self.staff, self.owner):
            for reason in ("", "   "):
                with self.subTest(actor=actor.role, reason=repr(reason)):
                    with self.assertRaises(ValidationError):
                        transition_order_status(
                            order_id=self.order.pk,
                            new_status=Order.Status.CANCELLED,
                            performed_by=actor,
                            reason=reason,
                        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=self.order,
            ).count(),
            history_before,
        )

    def test_normal_status_transitions_remain_unaffected(self):
        updated_order = transition_order_status(
            order_id=self.order.pk,
            new_status=Order.Status.CONFIRMED,
            performed_by=self.staff,
            reason="",
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CONFIRMED,
        )
        self.assertEqual(updated_order.pk, self.order.pk)

        self._advance_order(
            [
                Order.Status.PREPARING,
                Order.Status.READY,
                Order.Status.OUT_FOR_DELIVERY,
                Order.Status.DELIVERED,
            ]
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.DELIVERED,
        )


class OrderViewsTests(TestCase):

    def setUp(self):
        self.customer = User.objects.create_user(
            email="views-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.other_customer = User.objects.create_user(
            email="views-other@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        self.owner = User.objects.create_user(
            email="views-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="views-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

        self.developer = User.objects.create_user(
            email="views-developer@example.com",
            password="TestPass123!",
            role=UserRole.PLATFORM_DEVELOPER,
        )

        self.zone = DeliveryZone.objects.create(
            name="Views Test Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )

        category = Category.objects.create(
            name="Views Test Category",
            slug="views-test-category",
            is_active=True,
        )

        product = Product.objects.create(
            name="Views Test Product",
            slug="views-test-product",
            category=category,
            is_active=True,
        )

        variant = ProductVariant.objects.create(
            product=product,
            option_name="1 Kilogram",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

        Inventory.objects.create(
            variant=variant,
            quantity=Decimal("1000.000"),
        )

        self.order = self._create_order(
            customer=self.customer,
            suffix="first",
            variant=variant,
        )

        self.other_order = self._create_order(
            customer=self.other_customer,
            suffix="second",
            variant=variant,
        )

    def _create_order(self, *, customer, suffix, variant):
        CustomerProfile.objects.create(
            user=customer,
            display_name=f"Customer {suffix}",
        )

        address = Address.objects.create(
            user=customer,
            recipient_name=f"Recipient {suffix}",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details=f"Address {suffix}",
            is_active=True,
        )

        cart = Cart.objects.create(
            user=customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=variant,
            quantity=1,
        )

        return checkout(
            user=customer,
            address_id=address.pk,
        )

    def test_unauthenticated_user_cannot_access_order_pages(self):
        urls = [
            reverse("orders:list"),
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
        ]

        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)

    def test_unauthenticated_user_is_redirected_to_login_for_checkout(self):
        from urllib.parse import parse_qs, urlparse

        checkout_url = reverse("orders:checkout")
        login_url = reverse("accounts:login")

        get_response = self.client.get(checkout_url)

        self.assertEqual(get_response.status_code, 302)

        get_parts = urlparse(get_response.url)

        self.assertEqual(get_parts.path, login_url)
        self.assertEqual(
            parse_qs(get_parts.query).get("next"),
            [checkout_url],
        )

        post_response = self.client.post(checkout_url, {})

        self.assertEqual(post_response.status_code, 302)

        post_parts = urlparse(post_response.url)

        self.assertEqual(post_parts.path, login_url)
        self.assertEqual(
            parse_qs(post_parts.query).get("next"),
            [checkout_url],
        )

    def test_customer_sees_only_own_orders(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("orders:list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["orders"]),
            [self.order],
        )

    def test_store_owner_can_view_all_orders(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("orders:list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["orders"].count(),
            2,
        )

    def test_staff_can_view_all_orders(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("orders:list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["orders"].count(),
            2,
        )

    def test_platform_developer_cannot_access_order_list(self):
        self.client.force_login(self.developer)

        response = self.client.get(reverse("orders:list"))

        self.assertEqual(response.status_code, 403)

    def test_customer_can_view_own_order_details(self):
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["order"],
            self.order,
        )
        self.assertFalse(response.context["can_manage"])

    def test_customer_cannot_view_another_customer_order(self):
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": self.other_order.pk},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_customer_cannot_update_order_status(self):
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {"status": Order.Status.CONFIRMED},
        )

        self.assertEqual(response.status_code, 403)

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

    def test_staff_can_update_order_status(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.CONFIRMED,
                "reason": "تمت مراجعة الطلب",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CONFIRMED,
        )

        history = self.order.status_history.latest(
            "created_at"
        )

        self.assertEqual(
            history.performed_by,
            self.staff,
        )
        self.assertEqual(
            history.new_status,
            Order.Status.CONFIRMED,
        )

    def test_status_update_rejects_get_request(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 405)





    def test_owner_can_view_order_details(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_manage"])

    def test_owner_can_update_order_status(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.CONFIRMED,
                "reason": "موافقة صاحب المتجر",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.status,
            Order.Status.CONFIRMED,
        )

    def test_platform_developer_cannot_view_order_details(self):
        self.client.force_login(self.developer)

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 403)

    def test_platform_developer_cannot_update_order_status(self):
        self.client.force_login(self.developer)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {"status": Order.Status.CONFIRMED},
        )

        self.assertEqual(response.status_code, 403)

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

    def test_invalid_status_transition_does_not_change_order(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.DELIVERED,
                "reason": "اختبار انتقال غير مسموح",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

    def test_nonexistent_order_detail_returns_404(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": 999999},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_nonexistent_order_status_update_returns_404(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": 999999},
            ),
            {"status": Order.Status.CONFIRMED},
        )

        self.assertEqual(response.status_code, 404)
        
        
        
    def test_customer_can_open_checkout_page(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=self.order.items.first().variant,
            quantity=2,
        )

        response = self.client.get(
            reverse("orders:checkout")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "orders/checkout.html",
        )
        self.assertContains(response, "Views Test Zone")
        self.assertContains(response, "Views Test Product")

    def test_non_customer_cannot_open_checkout_page(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("orders:checkout")
        )

        self.assertEqual(response.status_code, 403)
        
        
        
        
    def test_customer_can_submit_checkout_and_create_order(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=self.order.items.first().variant,
            quantity=2,
        )

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.order.address_id,
                "customer_notes": "يرجى الاتصال قبل التوصيل",
            },
        )

        created_order = Order.objects.exclude(
            pk=self.order.pk
        ).get(customer=self.customer)

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": created_order.pk},
            ),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before + 1,
        )

        self.assertEqual(
            created_order.status,
            Order.Status.PENDING,
        )
        self.assertEqual(created_order.subtotal, 200)
        self.assertEqual(created_order.delivery_fee, 20)
        self.assertEqual(created_order.grand_total, 220)
        self.assertEqual(
            created_order.customer_notes,
            "يرجى الاتصال قبل التوصيل",
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.CONVERTED)
        
        
        
        
        
    def test_checkout_rejects_another_customers_address(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=self.order.items.first().variant,
            quantity=2,
        )

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.other_order.address_id,
                "customer_notes": "اختبار عنوان غير مملوك",
            },
        )

        self.assertRedirects(
            response,
            reverse("orders:checkout"),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before,
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.ACTIVE)

        messages_list = list(response.wsgi_request._messages)
        self.assertTrue(messages_list)
        
        
        
        
    def test_checkout_rejects_inactive_address(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=self.order.items.first().variant,
            quantity=2,
        )

        self.order.address.is_active = False
        self.order.address.save(update_fields=["is_active"])

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.order.address_id,
                "customer_notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("orders:checkout"),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before,
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            list(response.wsgi_request._messages)
        )
        
        
        
        
    def test_checkout_rejects_order_below_delivery_minimum(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=self.order.items.first().variant,
            quantity=2,
        )

        self.zone.minimum_order = "500.00"
        self.zone.save(update_fields=["minimum_order"])

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.order.address_id,
                "customer_notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("orders:checkout"),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before,
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            list(response.wsgi_request._messages)
        )
        
        
        
        
    def test_checkout_rejects_empty_cart(self):
        self.client.force_login(self.customer)

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.order.address_id,
                "customer_notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("orders:checkout"),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before,
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            list(response.wsgi_request._messages)
        )
        
        
        
        
    def test_checkout_rejects_unavailable_product(self):
        self.client.force_login(self.customer)

        variant = self.order.items.first().variant

        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        CartItem.objects.create(
            cart=cart,
            variant=variant,
            quantity=2,
        )

        variant.is_available = False
        variant.save(update_fields=["is_available"])

        orders_count_before = Order.objects.filter(
            customer=self.customer
        ).count()

        response = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": self.order.address_id,
                "customer_notes": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("orders:checkout"),
        )

        self.assertEqual(
            Order.objects.filter(
                customer=self.customer
            ).count(),
            orders_count_before,
        )

        cart.refresh_from_db()
        self.assertEqual(cart.status, Cart.Status.ACTIVE)

        self.assertTrue(
            list(response.wsgi_request._messages)
        )
        
        
    def test_staff_sees_stock_snapshot_and_warning_in_order_details(self):
        self.client.force_login(self.staff)

        item = self.order.items.first()
        item.stock_quantity_at_order = Decimal("0.500")
        item.stock_warning = True
        item.save(
            update_fields=[
                "stock_quantity_at_order",
                "stock_warning",
            ]
        )

        response = self.client.get(
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "المخزون وقت الطلب")
        self.assertContains(response, "0,500")
        self.assertContains(response, "تحذير نقص المخزون")
        
    def test_customer_does_not_see_stock_snapshot_or_warning(self):
        self.client.force_login(self.customer)

        item = self.order.items.first()
        item.stock_quantity_at_order = Decimal("0.500")
        item.stock_warning = True
        item.save(update_fields=["stock_quantity_at_order", "stock_warning"])

        response = self.client.get(
            reverse("orders:detail", kwargs={"order_id": self.order.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "المخزون وقت الطلب")
        self.assertNotContains(response, "تحذير نقص المخزون")

    def test_customer_can_cancel_own_order(self):
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse(
                "orders:cancel",
                kwargs={"order_id": self.order.pk},
            ),
            {},
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )
        self.assertTrue(
            list(response.wsgi_request._messages)
        )

    def test_customer_cannot_cancel_another_customers_order(self):
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse(
                "orders:cancel",
                kwargs={"order_id": self.other_order.pk},
            ),
            {},
        )

        self.assertEqual(response.status_code, 404)

        self.other_order.refresh_from_db()

        self.assertEqual(
            self.other_order.status,
            Order.Status.PENDING,
        )

    def test_cancel_view_rejects_get_request(self):
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse(
                "orders:cancel",
                kwargs={"order_id": self.order.pk},
            )
        )

        self.assertEqual(response.status_code, 405)

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

    def test_non_customer_cannot_use_customer_cancellation(self):
        for actor in (self.owner, self.staff, self.developer):
            with self.subTest(actor=actor.role):
                self.client.force_login(actor)

                response = self.client.post(
                    reverse(
                        "orders:cancel",
                        kwargs={"order_id": self.order.pk},
                    ),
                    {},
                )

                self.assertEqual(response.status_code, 403)

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )

    def test_customer_cannot_cancel_after_out_for_delivery(self):
        Order.objects.filter(pk=self.order.pk).update(
            status=Order.Status.OUT_FOR_DELIVERY
        )

        self.client.force_login(self.customer)

        response = self.client.post(
            reverse(
                "orders:cancel",
                kwargs={"order_id": self.order.pk},
            ),
            {},
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.OUT_FOR_DELIVERY,
        )
        self.assertTrue(
            list(response.wsgi_request._messages)
        )


    def test_can_cancel_false_for_owning_customer_with_ineligible_status(self):
        self.client.force_login(self.customer)

        ineligible_statuses = (
            Order.Status.OUT_FOR_DELIVERY,
            Order.Status.DELIVERED,
            Order.Status.CANCELLED,
            Order.Status.REJECTED,
            Order.Status.PARTIALLY_RETURNED,
            Order.Status.RETURNED,
        )

        for status in ineligible_statuses:
            with self.subTest(status=status):
                Order.objects.filter(pk=self.order.pk).update(
                    status=status
                )

                response = self.client.get(
                    reverse(
                        "orders:detail",
                        kwargs={"order_id": self.order.pk},
                    )
                )

                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["can_cancel"])

    def test_can_cancel_false_for_store_roles(self):
        for actor in (self.owner, self.staff):
            with self.subTest(actor=actor.role):
                self.client.force_login(actor)

                response = self.client.get(
                    reverse(
                        "orders:detail",
                        kwargs={"order_id": self.order.pk},
                    )
                )

                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["can_cancel"])
                self.assertTrue(response.context["can_manage"])

    def test_can_cancel_true_for_owning_customer_with_eligible_status(self):
        self.client.force_login(self.customer)

        eligible_statuses = (
            Order.Status.PENDING,
            Order.Status.CONFIRMED,
            Order.Status.PREPARING,
            Order.Status.READY,
        )

        for status in eligible_statuses:
            with self.subTest(status=status):
                Order.objects.filter(pk=self.order.pk).update(
                    status=status
                )

                response = self.client.get(
                    reverse(
                        "orders:detail",
                        kwargs={"order_id": self.order.pk},
                    )
                )

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["can_cancel"])
                self.assertFalse(response.context["can_manage"])

    def test_staff_can_cancel_through_status_endpoint_with_reason(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.CANCELLED,
                "reason": "إلغاء من الموظف",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

        history = self.order.status_history.latest("created_at")

        self.assertEqual(history.performed_by, self.staff)
        self.assertEqual(history.new_status, Order.Status.CANCELLED)
        self.assertEqual(history.reason, "إلغاء من الموظف")

    def test_owner_can_cancel_through_status_endpoint_with_reason(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.CANCELLED,
                "reason": "إلغاء من مالك المتجر",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.CANCELLED,
        )

        history = self.order.status_history.latest("created_at")

        self.assertEqual(history.performed_by, self.owner)
        self.assertEqual(history.new_status, Order.Status.CANCELLED)
        self.assertEqual(history.reason, "إلغاء من مالك المتجر")

    def test_empty_cancellation_reason_rejected_by_view(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse(
                "orders:update_status",
                kwargs={"order_id": self.order.pk},
            ),
            {
                "status": Order.Status.CANCELLED,
                "reason": "   ",
            },
        )

        self.assertRedirects(
            response,
            reverse(
                "orders:detail",
                kwargs={"order_id": self.order.pk},
            ),
        )

        self.order.refresh_from_db()

        self.assertEqual(
            self.order.status,
            Order.Status.PENDING,
        )
        self.assertTrue(
            list(response.wsgi_request._messages)
        )

class OrderAuditTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ord-audit-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="ord-audit-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="ord-audit-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Audit Customer",
        )
        self.zone = DeliveryZone.objects.create(
            name="Audit Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
        )
        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Audit Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Audit Address",
            is_active=True,
        )
        category = Category.objects.create(
            name="Audit Category",
            slug="audit-category",
            is_active=True,
        )
        product = Product.objects.create(
            name="Audit Product",
            slug="audit-product",
            category=category,
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=product,
            option_name="1 Kg",
            quantity_value="1.000",
            unit="kg",
            sale_price="100.00",
            cost_price="70.00",
            is_available=True,
        )

        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("1000.000"),
        )

    def _cart(self):
        cart = Cart.objects.create(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )
        CartItem.objects.create(cart=cart, variant=self.variant, quantity=1)
        return cart

    def _make_order(self, status=Order.Status.PENDING):
        order = Order.objects.create(
            order_number=f"AUD-TEST-{uuid4().hex[:8].upper()}",
            customer=self.customer,
            delivery_zone=self.zone,
            recipient_name="Audit Recipient",
            phone="01000000000",
            address_details="Audit Address",
            subtotal=Decimal("100.00"),
            delivery_fee=Decimal("20.00"),
            grand_total=Decimal("120.00"),
            status=status,
        )
        OrderItem.objects.create(
            order=order,
            product_name="Audit Product",
            option_name="1 Kg",
            quantity_value=Decimal("1.000"),
            variant=self.variant,
            unit="kg",
            quantity=Decimal(1),
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00"),
        )
        return order

    def test_checkout_creates_single_audit(self):
        self._cart()

        order = checkout(user=self.customer, address_id=self.address.pk)

        logs = AuditLog.objects.filter(
            entity="orders.Order",
            entity_id=str(order.pk),
        )

        self.assertEqual(logs.count(), 1)
        log = logs.get()
        self.assertEqual(log.action, AuditLog.Action.CREATE)
        self.assertEqual(log.actor, self.customer)
        self.assertIn(order.order_number, log.summary)

    def test_status_change_logs_previous_and_new(self):
        order = self._make_order()

        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.CONFIRMED,
            performed_by=self.staff,
            reason="confirm",
        )

        log = AuditLog.objects.get(entity="orders.Order")
        self.assertEqual(log.action, AuditLog.Action.STATUS_CHANGE)
        self.assertEqual(log.actor, self.staff)
        self.assertIn("from=pending", log.summary)
        self.assertIn("to=confirmed", log.summary)

    def test_invalid_transition_creates_no_audit(self):
        order = self._make_order()

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.staff,
                reason="bad",
            )

        self.assertEqual(AuditLog.objects.count(), 0)

    def test_cancel_creates_single_audit(self):
        order = self._make_order(status=Order.Status.PENDING)

        cancel_order_by_customer(
            order_id=order.pk,
            customer=self.customer,
            reason="إلغاء",
        )

        logs = AuditLog.objects.filter(
            entity="orders.Order",
            action=AuditLog.Action.CANCEL,
        )
        self.assertEqual(logs.count(), 1)
        self.assertIn(order.order_number, logs.get().summary)

    def test_audit_failure_rolls_back_checkout(self):
        from unittest.mock import patch

        self._cart()
        before = Order.objects.count()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                checkout(user=self.customer, address_id=self.address.pk)

        self.assertEqual(Order.objects.count(), before)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_failed_checkout_creates_no_audit(self):
        self._cart()
        inactive = Address.objects.create(
            user=self.customer,
            recipient_name="Inactive",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Inactive Address",
            is_active=False,
        )

        with self.assertRaises(ValidationError):
            checkout(user=self.customer, address_id=inactive.pk)

        self.assertEqual(AuditLog.objects.count(), 0)

    def test_audit_failure_rolls_back_status_transition(self):
        order = self._make_order(status=Order.Status.PENDING)
        history_before = OrderStatusHistory.objects.filter(
            order=order,
        ).count()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                transition_order_status(
                    order_id=order.pk,
                    new_status=Order.Status.CONFIRMED,
                    performed_by=self.staff,
                    reason="confirm",
                )

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(
            OrderStatusHistory.objects.filter(order=order).count(),
            history_before,
        )
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_audit_failure_rolls_back_customer_cancellation(self):
        order = self._make_order(status=Order.Status.PENDING)
        history_before = OrderStatusHistory.objects.filter(
            order=order,
        ).count()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                cancel_order_by_customer(
                    order_id=order.pk,
                    customer=self.customer,
                    reason="إلغاء",
                )

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(
            OrderStatusHistory.objects.filter(order=order).count(),
            history_before,
        )
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_cancel_via_transition_logs_single_cancel_audit(self):
        order = self._make_order(status=Order.Status.PENDING)

        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.staff,
            reason="إلغاء من الموظف",
        )

        logs = AuditLog.objects.filter(
            entity="orders.Order",
            entity_id=str(order.pk),
            action=AuditLog.Action.CANCEL,
        )

        self.assertEqual(logs.count(), 1)

        log = logs.get()

        self.assertEqual(log.actor, self.staff)
        self.assertEqual(log.entity, "orders.Order")
        self.assertEqual(log.entity_id, str(order.pk))
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_rejected_customer_cancellation_creates_no_audit(self):
        order = self._make_order(status=Order.Status.OUT_FOR_DELIVERY)
        history_before = OrderStatusHistory.objects.filter(
            order=order,
        ).count()

        with self.assertRaises(ValidationError):
            cancel_order_by_customer(
                order_id=order.pk,
                customer=self.customer,
                reason="محاولة غير مصرحة",
            )

        order.refresh_from_db()

        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)
        self.assertEqual(
            OrderStatusHistory.objects.filter(order=order).count(),
            history_before,
        )
        self.assertEqual(AuditLog.objects.count(), 0)
