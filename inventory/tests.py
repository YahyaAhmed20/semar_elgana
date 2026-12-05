
from decimal import Decimal
from django.urls import reverse
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from .services import (
    change_stock,
    deduct_stock,
    release_stock,
    reserve_stock,
    update_low_stock_threshold,
)
from accounts.models import User, UserRole
from catalog.models import Category, Product, ProductVariant
from orders.models import Order, OrderItem
from orders.services import transition_order_status

from .models import Inventory, StockMovement
from .services import change_stock


class InventoryServiceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="owner@example.com",
            password="TestPassword123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="staff@example.com",
            password="TestPassword123!",
            role=UserRole.STAFF,
        )

        self.customer = User.objects.create_user(
            email="customer@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        category = Category.objects.create(
            name="Fruits",
            slug="fruits",
            is_active=True,
        )

        product = Product.objects.create(
            name="Apples",
            category=category,
            slug="apples",
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=product,
            option_name="1 kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("40.00"),
            is_available=True,
        )

    def test_addition_records_decimal_stock_movement(self):
        inventory, movement = change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("25.500"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Initial stock",
            user=self.owner,
        )

        self.assertEqual(inventory.quantity, Decimal("25.500"))
        self.assertEqual(movement.quantity_before, Decimal("0.000"))
        self.assertEqual(movement.quantity_after, Decimal("25.500"))
        self.assertEqual(movement.created_by, self.owner)

    def test_removal_updates_stock(self):
        change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("10.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Initial stock",
            user=self.owner,
        )

        inventory, movement = change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("2.250"),
            movement_type=StockMovement.MovementType.REMOVAL,
            reason="Damaged products",
            user=self.staff,
        )

        self.assertEqual(inventory.quantity, Decimal("7.750"))
        self.assertEqual(movement.quantity_before, Decimal("10.000"))
        self.assertEqual(movement.quantity_after, Decimal("7.750"))

    def test_adjustment_sets_absolute_stock_quantity(self):
        change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("10.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Initial stock",
            user=self.owner,
        )

        inventory, movement = change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("6.500"),
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            reason="Physical stock count",
            user=self.owner,
        )

        self.assertEqual(inventory.quantity, Decimal("6.500"))
        self.assertEqual(movement.quantity_before, Decimal("10.000"))
        self.assertEqual(movement.quantity_after, Decimal("6.500"))

    def test_removal_cannot_make_stock_negative(self):
        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("1.000"),
                movement_type=StockMovement.MovementType.REMOVAL,
                reason="Test removal",
                user=self.owner,
            )

        self.assertFalse(Inventory.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_customer_cannot_change_stock(self):
        with self.assertRaises(PermissionDenied):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("5.000"),
                movement_type=StockMovement.MovementType.ADDITION,
                reason="Unauthorized",
                user=self.customer,
            )

        self.assertFalse(Inventory.objects.exists())

    def test_movement_requires_reason(self):
        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("5.000"),
                movement_type=StockMovement.MovementType.ADDITION,
                reason="   ",
                user=self.owner,
            )

        self.assertFalse(Inventory.objects.exists())

    def test_quantity_rejects_more_than_three_decimal_places(self):
        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("1.1234"),
                movement_type=StockMovement.MovementType.ADDITION,
                reason="Invalid precision",
                user=self.owner,
            )



    def test_addition_cannot_exceed_max_stock_quantity(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("999999999.999"),
        )

        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("0.001"),
                movement_type=StockMovement.MovementType.ADDITION,
                reason="Overflow test",
                user=self.owner,
            )

        inventory = Inventory.objects.get(variant=self.variant)
        self.assertEqual(
            inventory.quantity,
            Decimal("999999999.999"),
        )
        self.assertFalse(StockMovement.objects.exists())


    def test_reference_cannot_exceed_100_characters(self):
        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=Decimal("5.000"),
                movement_type=StockMovement.MovementType.ADDITION,
                reason="Reference validation test",
                reference="R" * 101,
                user=self.owner,
            )

        self.assertFalse(Inventory.objects.exists())
        self.assertFalse(StockMovement.objects.exists())




    def test_update_low_stock_threshold(self):
        inventory = Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )

        updated = update_low_stock_threshold(
            variant_id=self.variant.pk,
            threshold="5.500",
            user=self.owner,
        )

        self.assertEqual(updated.pk, inventory.pk)
        self.assertEqual(
            updated.low_stock_threshold,
            Decimal("5.500"),
        )

    def test_update_threshold_creates_inventory_if_missing(self):
        updated = update_low_stock_threshold(
            variant_id=self.variant.pk,
            threshold="3.000",
            user=self.owner,
        )

        self.assertEqual(updated.quantity, Decimal("0.000"))
        self.assertEqual(
            updated.low_stock_threshold,
            Decimal("3.000"),
        )
        self.assertTrue(
            Inventory.objects.filter(variant=self.variant).exists()
        )

    def test_update_threshold_rejects_negative_value(self):
        with self.assertRaises(ValidationError):
            update_low_stock_threshold(
                variant_id=self.variant.pk,
                threshold="-1.000",
                user=self.owner,
            )

        self.assertFalse(Inventory.objects.exists())

    def test_update_threshold_rejects_more_than_three_decimal_places(self):
        with self.assertRaises(ValidationError):
            update_low_stock_threshold(
                variant_id=self.variant.pk,
                threshold="1.1234",
                user=self.owner,
            )

        self.assertFalse(Inventory.objects.exists())

    def test_customer_cannot_update_low_stock_threshold(self):
        with self.assertRaises(PermissionDenied):
            update_low_stock_threshold(
                variant_id=self.variant.pk,
                threshold="5.000",
                user=self.customer,
            )

        self.assertFalse(Inventory.objects.exists())




class InventoryViewTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="view-owner@example.com",
            password="TestPassword123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="view-staff@example.com",
            password="TestPassword123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="view-customer@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        category = Category.objects.create(
            name="Fruits",
            slug="view-fruits",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Apples",
            category=category,
            slug="view-apples",
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="1 kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("40.00"),
            is_available=True,
        )
        self.second_variant = ProductVariant.objects.create(
            product=self.product,
            option_name="2 kg",
            quantity_value=Decimal("2.000"),
            unit="kg",
            sale_price=Decimal("75.00"),
            is_available=True,
        )

    def login_as(self, user):
        self.client.force_login(user)

    def test_anonymous_user_is_redirected_from_inventory(self):
        response = self.client.get(reverse("inventory:list"))
        self.assertEqual(response.status_code, 302)

    def test_customer_cannot_access_inventory(self):
        self.login_as(self.customer)

        response = self.client.get(reverse("inventory:list"))

        self.assertEqual(response.status_code, 403)

    def test_owner_can_view_inventory(self):
        self.login_as(self.owner)

        response = self.client.get(reverse("inventory:list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "inventory/inventory_list.html")

    def test_staff_can_view_inventory(self):
        self.login_as(self.staff)

        response = self.client.get(reverse("inventory:list"))

        self.assertEqual(response.status_code, 200)

    
    def test_inventory_list_search_filters_products(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        self.login_as(self.owner)

        response = self.client.get(
            reverse("inventory:list"),
            {"search": "Apples"},
        )

        self.assertEqual(response.status_code, 200)

        items = list(response.context["inventory_items"])

        self.assertEqual(len(items), 2)
        self.assertEqual(
            {item.pk for item in items},
            {self.variant.pk, self.second_variant.pk},
        )
        

    def test_inventory_list_filters_low_stock_items(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("1.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        Inventory.objects.create(
            variant=self.second_variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        self.login_as(self.owner)

        response = self.client.get(
            reverse("inventory:list"),
            {"low_stock": "1"},
        )

        self.assertEqual(response.status_code, 200)
        items = list(response.context["inventory_items"])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0], self.variant)

    def test_owner_can_open_stock_movement_form(self):
        self.login_as(self.owner)

        response = self.client.get(reverse("inventory:movement_create"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "inventory/stock_movement_form.html",
        )
        
        
        
        
    def test_inventory_list_includes_variants_without_inventory_records(self):
        self.login_as(self.owner)

        response = self.client.get(reverse("inventory:list"))

        self.assertEqual(response.status_code, 200)

        items = list(response.context["inventory_items"])

        self.assertEqual(len(items), 2)

        for item in items:
            self.assertEqual(item.stock_quantity, Decimal("0.000"))
            self.assertEqual(item.low_stock_threshold, Decimal("0.000"))
            self.assertTrue(item.is_low_stock)
            self.assertIsNone(item.stock_updated_at)

        self.assertFalse(Inventory.objects.exists())

    def test_owner_can_record_stock_addition(self):
        self.login_as(self.owner)

        response = self.client.post(
            reverse("inventory:movement_create"),
            {
                "variant_id": str(self.variant.pk),
                "movement_type": StockMovement.MovementType.ADDITION,
                "quantity": "10.500",
                "reason": "Initial stock",
                "reference": "INV-001",
            },
        )

        self.assertRedirects(
            response,
            reverse("inventory:movements"),
        )
        inventory = Inventory.objects.get(variant=self.variant)
        movement = StockMovement.objects.get(variant=self.variant)

        self.assertEqual(inventory.quantity, Decimal("10.500"))
        self.assertEqual(movement.quantity_after, Decimal("10.500"))
        self.assertEqual(movement.created_by, self.owner)
        self.assertEqual(movement.reference, "INV-001")

        from django.contrib.messages import get_messages

        self.assertTrue(list(get_messages(response.wsgi_request)))

    def test_staff_can_record_stock_removal(self):
        change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("10.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Initial stock",
            user=self.owner,
        )
        self.login_as(self.staff)

        response = self.client.post(
            reverse("inventory:movement_create"),
            {
                "variant_id": str(self.variant.pk),
                "movement_type": StockMovement.MovementType.REMOVAL,
                "quantity": "3.000",
                "reason": "Damaged products",
                "reference": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("inventory:movements"),
        )
        inventory = Inventory.objects.get(variant=self.variant)
        self.assertEqual(inventory.quantity, Decimal("7.000"))

        from django.contrib.messages import get_messages

        self.assertTrue(list(get_messages(response.wsgi_request)))

    def test_invalid_quantity_does_not_create_movement(self):
        self.login_as(self.owner)

        response = self.client.post(
            reverse("inventory:movement_create"),
            {
                "variant_id": str(self.variant.pk),
                "movement_type": StockMovement.MovementType.ADDITION,
                "quantity": "1.1234",
                "reason": "Invalid quantity",
                "reference": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Inventory.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_invalid_variant_does_not_create_movement(self):
        self.login_as(self.owner)

        response = self.client.post(
            reverse("inventory:movement_create"),
            {
                "variant_id": "999999",
                "movement_type": StockMovement.MovementType.ADDITION,
                "quantity": "5.000",
                "reason": "Test",
                "reference": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Inventory.objects.exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_customer_cannot_record_stock_movement(self):
        self.login_as(self.customer)

        response = self.client.post(
            reverse("inventory:movement_create"),
            {
                "variant_id": str(self.variant.pk),
                "movement_type": StockMovement.MovementType.ADDITION,
                "quantity": "5.000",
                "reason": "Unauthorized",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Inventory.objects.exists())

    def test_owner_can_view_stock_movement_history(self):
        change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("5.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Initial stock",
            user=self.owner,
        )
        self.login_as(self.owner)

        response = self.client.get(reverse("inventory:movements"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "inventory/stock_movement_list.html",
        )
        self.assertEqual(len(response.context["movements"]), 1)

    def test_movement_history_can_be_filtered_by_variant(self):
        change_stock(
            variant_id=self.variant.pk,
            quantity=Decimal("5.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="First variant",
            user=self.owner,
        )
        change_stock(
            variant_id=self.second_variant.pk,
            quantity=Decimal("8.000"),
            movement_type=StockMovement.MovementType.ADDITION,
            reason="Second variant",
            user=self.owner,
        )
        self.login_as(self.owner)

        response = self.client.get(
            reverse("inventory:movements"),
            {"variant_id": str(self.second_variant.pk)},
        )

        self.assertEqual(response.status_code, 200)
        movements = list(response.context["movements"])
        self.assertEqual(len(movements), 1)
        self.assertEqual(movements[0].variant, self.second_variant)

    def test_movement_history_returns_404_for_invalid_variant(self):
        self.login_as(self.owner)

        response = self.client.get(
            reverse("inventory:movements"),
            {"variant_id": "invalid"},
        )

        self.assertEqual(response.status_code, 404)

    
    def test_owner_can_update_stock_threshold(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        self.login_as(self.owner)

        response = self.client.post(
            reverse(
                "inventory:threshold_update",
                args=[self.variant.pk],
            ),
            {"low_stock_threshold": "5.500"},
        )

        self.assertRedirects(response, reverse("inventory:list"))
        inventory = Inventory.objects.get(variant=self.variant)
        self.assertEqual(
            inventory.low_stock_threshold,
            Decimal("5.500"),
        )

    def test_staff_can_update_threshold_and_create_inventory(self):
        self.login_as(self.staff)

        response = self.client.post(
            reverse(
                "inventory:threshold_update",
                args=[self.variant.pk],
            ),
            {"low_stock_threshold": "3.000"},
        )

        self.assertRedirects(response, reverse("inventory:list"))
        inventory = Inventory.objects.get(variant=self.variant)
        self.assertEqual(inventory.quantity, Decimal("0.000"))
        self.assertEqual(
            inventory.low_stock_threshold,
            Decimal("3.000"),
        )
        

    def test_customer_cannot_update_stock_threshold(self):
        self.login_as(self.customer)

        response = self.client.post(
            reverse(
                "inventory:threshold_update",
                args=[self.variant.pk],
            ),
            {"low_stock_threshold": "5.000"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Inventory.objects.exists())

    def test_invalid_threshold_does_not_change_existing_value(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        self.login_as(self.owner)

        response = self.client.post(
            reverse(
                "inventory:threshold_update",
                args=[self.variant.pk],
            ),
            {"low_stock_threshold": "-1.000"},
        )

        self.assertRedirects(response, reverse("inventory:list"))
        inventory = Inventory.objects.get(variant=self.variant)
        self.assertEqual(
            inventory.low_stock_threshold,
            Decimal("2.000"),
        )

    def test_threshold_update_returns_404_for_unknown_variant(self):
        self.login_as(self.owner)

        response = self.client.post(
            reverse(
                "inventory:threshold_update",
                args=[999999],
            ),
            {"low_stock_threshold": "5.000"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Inventory.objects.exists())



    def test_inventory_list_displays_threshold_update_form(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("10.000"),
            low_stock_threshold=Decimal("2.000"),
        )
        self.login_as(self.owner)

        response = self.client.get(reverse("inventory:list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse(
                "inventory:threshold_update",
                args=[self.variant.pk],
            ),
        )


class StockMovementAuditTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="inv-audit-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        category = Category.objects.create(
            name="Audit Cat",
            slug="audit-cat",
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

    def test_success_creates_single_audit_log(self):
        from audit.models import AuditLog
        from inventory.services import change_stock

        _, movement = change_stock(
            variant_id=self.variant.pk,
            quantity=5,
            movement_type="addition",
            reason="manual add",
            user=self.owner,
        )

        logs = AuditLog.objects.filter(
            entity="inventory.StockMovement",
            entity_id=str(movement.pk),
        )

        self.assertEqual(logs.count(), 1)

        log = logs.get()

        self.assertEqual(log.actor, self.owner)
        self.assertEqual(log.action, AuditLog.Action.RESTOCK)
        self.assertIn("movement_type=addition", log.summary)
        self.assertIn("quantity=5", log.summary)

    def test_failure_creates_no_audit_log(self):
        from audit.models import AuditLog
        from inventory.services import change_stock

        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant.pk,
                quantity=5,
                movement_type="invalid",
                reason="bad",
                user=self.owner,
            )

        self.assertEqual(AuditLog.objects.count(), 0)

    def test_single_call_does_not_duplicate_audit(self):
        from audit.models import AuditLog
        from inventory.services import change_stock

        change_stock(
            variant_id=self.variant.pk,
            quantity=1,
            movement_type="addition",
            reason="once",
            user=self.owner,
        )

        self.assertEqual(AuditLog.objects.count(), 1)

    def test_audit_failure_rolls_back_stock_change(self):
        from unittest.mock import patch

        from audit.models import AuditLog
        from inventory.models import Inventory, StockMovement
        from inventory.services import change_stock

        with patch(
            "audit.services.record_audit",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                change_stock(
                    variant_id=self.variant.pk,
                    quantity=5,
                    movement_type="addition",
                    reason="rollback",
                    user=self.owner,
                )

        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(Inventory.objects.exists())
        self.assertEqual(AuditLog.objects.count(), 0)


class InventoryReservationTests(TestCase):
    def setUp(self):
        from unittest.mock import patch  # noqa: F401

        self.owner = User.objects.create_user(
            email="res-owner@example.com",
            password="TestPassword123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="res-customer@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        category = Category.objects.create(
            name="ResCat",
            slug="res-cat",
            is_active=True,
        )
        product = Product.objects.create(
            name="ResProduct",
            category=category,
            slug="res-product",
            is_active=True,
        )
        self.variant1 = ProductVariant.objects.create(
            product=product,
            option_name="1kg",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("10.00"),
            is_available=True,
        )
        self.variant2 = ProductVariant.objects.create(
            product=product,
            option_name="2kg",
            quantity_value=Decimal("2.000"),
            unit="kg",
            sale_price=Decimal("18.00"),
            is_available=True,
        )
        Inventory.objects.create(
            variant=self.variant1, quantity=Decimal("50.000")
        )
        Inventory.objects.create(
            variant=self.variant2, quantity=Decimal("50.000")
        )

    def _inventory(self, variant):
        return Inventory.objects.get(variant=variant)

    def _create_order(self, status, items):
        order = Order.objects.create(
            order_number=f"SEM-TEST-{Order.objects.count() + 1:05d}",
            customer=self.customer,
            customer_name="Customer",
            recipient_name="Customer",
            phone="0500000000",
            address_details="Address",
            delivery_zone_name="Zone",
            delivery_fee=Decimal("0.00"),
            subtotal=Decimal("0.00"),
            discount_total=Decimal("0.00"),
            grand_total=Decimal("0.00"),
            status=status,
            stock_reserved=True,
        )
        for variant, quantity in items:
            line_total = (variant.sale_price * quantity).quantize(
                Decimal("0.01")
            )
            OrderItem.objects.create(
                order=order,
                variant=variant,
                product=variant.product,
                product_name=variant.product.name,
                option_name=variant.option_name,
                quantity_value=variant.quantity_value,
                unit=variant.unit,
                unit_price=variant.sale_price,
                quantity=quantity,
                discount_amount=Decimal("0.00"),
                line_total=line_total,
            )
        return order

    def test_reserve_30_of_50(self):
        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("50.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("30.000"))
        self.assertEqual(inv.available_quantity, Decimal("20.000"))

    def test_reserve_more_than_available_rejected(self):
        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        with self.assertRaises(ValidationError):
            reserve_stock(
                variant_quantities=[(self.variant1.pk, Decimal("25"))],
                user=self.customer,
            )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.reserved_quantity, Decimal("30.000"))

    def test_deliver_deducts_reserved_once(self):
        from unittest.mock import patch

        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        order = self._create_order(
            Order.Status.OUT_FOR_DELIVERY,
            [(self.variant1, Decimal("30"))],
        )
        with patch("commissions.services.accrue_for_order"):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.owner,
            )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("20.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))
        self.assertEqual(inv.available_quantity, Decimal("20.000"))

    def test_cancel_releases_reservation(self):
        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        order = self._create_order(
            Order.Status.PENDING,
            [(self.variant1, Decimal("30"))],
        )
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.owner,
            reason="customer request",
        )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("50.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))

    def test_reject_releases_reservation_once(self):
        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        order = self._create_order(
            Order.Status.PENDING,
            [(self.variant1, Decimal("30"))],
        )
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.REJECTED,
            performed_by=self.owner,
        )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))
        # Repeating a terminal transition is rejected (no double release).
        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.REJECTED,
                performed_by=self.owner,
            )
        self.assertEqual(
            self._inventory(self.variant1).reserved_quantity,
            Decimal("0.000"),
        )

    def test_repeat_delivered_does_not_double_deduct(self):
        from unittest.mock import patch

        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        order = self._create_order(
            Order.Status.OUT_FOR_DELIVERY,
            [(self.variant1, Decimal("30"))],
        )
        with patch("commissions.services.accrue_for_order"):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.owner,
            )
            with self.assertRaises(ValidationError):
                transition_order_status(
                    order_id=order.pk,
                    new_status=Order.Status.DELIVERED,
                    performed_by=self.owner,
                )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("20.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))

    def test_manual_removal_cannot_take_reserved(self):
        reserve_stock(
            variant_quantities=[(self.variant1.pk, Decimal("30"))],
            user=self.customer,
        )
        with self.assertRaises(ValidationError):
            change_stock(
                variant_id=self.variant1.pk,
                quantity=Decimal("25"),
                movement_type=StockMovement.MovementType.REMOVAL,
                reason="manual",
                user=self.owner,
            )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("50.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("30.000"))

    def test_multi_variant_reservation_is_atomic(self):
        reserve_stock(
            variant_quantities=[
                (self.variant1.pk, Decimal("30")),
                (self.variant2.pk, Decimal("40")),
            ],
            user=self.customer,
        )
        # Second reservation: v2 exceeds available (10 left) -> whole call fails.
        with self.assertRaises(ValidationError):
            reserve_stock(
                variant_quantities=[
                    (self.variant1.pk, Decimal("10")),
                    (self.variant2.pk, Decimal("60")),
                ],
                user=self.customer,
            )
        # v1 must remain at 30 (no partial reservation).
        self.assertEqual(
            self._inventory(self.variant1).reserved_quantity,
            Decimal("30.000"),
        )
        self.assertEqual(
            self._inventory(self.variant2).reserved_quantity,
            Decimal("40.000"),
        )

    def _variant_without_inventory(self):
        return ProductVariant.objects.create(
            product=self.variant1.product,
            option_name="3kg",
            quantity_value=Decimal("3.000"),
            unit="kg",
            sale_price=Decimal("30.00"),
            is_available=True,
        )

    def test_reserve_without_inventory_rejected(self):
        variant3 = self._variant_without_inventory()
        with self.assertRaises(ValidationError):
            reserve_stock(
                variant_quantities=[(variant3.pk, Decimal("5"))],
                user=self.customer,
            )

    def test_mixed_tracked_untracked_no_partial(self):
        variant3 = self._variant_without_inventory()
        with self.assertRaises(ValidationError):
            reserve_stock(
                variant_quantities=[
                    (self.variant1.pk, Decimal("10")),
                    (variant3.pk, Decimal("5")),
                ],
                user=self.customer,
            )
        self.assertEqual(
            self._inventory(self.variant1).reserved_quantity,
            Decimal("0.000"),
        )

    def test_duplicate_variant_aggregates(self):
        reserve_stock(
            variant_quantities=[
                (self.variant1.pk, Decimal("20")),
                (self.variant1.pk, Decimal("10")),
            ],
            user=self.customer,
        )
        self.assertEqual(
            self._inventory(self.variant1).reserved_quantity,
            Decimal("30.000"),
        )

    def test_duplicate_variant_over_available_rejected(self):
        with self.assertRaises(ValidationError):
            reserve_stock(
                variant_quantities=[
                    (self.variant1.pk, Decimal("30")),
                    (self.variant1.pk, Decimal("30")),
                ],
                user=self.customer,
            )
        inv = self._inventory(self.variant1)
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))
        self.assertEqual(inv.quantity, Decimal("50.000"))

    def test_old_unreserved_order_unaffected(self):
        from unittest.mock import patch

        order = self._create_order(
            Order.Status.OUT_FOR_DELIVERY,
            [(self.variant1, Decimal("30"))],
        )
        order.stock_reserved = False
        order.save(update_fields=["stock_reserved"])

        with patch("commissions.services.accrue_for_order"):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.owner,
            )

        inv = self._inventory(self.variant1)
        self.assertEqual(inv.quantity, Decimal("50.000"))
        self.assertEqual(inv.reserved_quantity, Decimal("0.000"))

    def test_inconsistent_deduct_no_partial(self):
        reserve_stock(
            variant_quantities=[
                (self.variant1.pk, Decimal("30")),
                (self.variant2.pk, Decimal("40")),
            ],
            user=self.customer,
        )
        # Simulate a lost/corrupted reservation on v2.
        inv2 = self._inventory(self.variant2)
        inv2.reserved_quantity = Decimal("0.000")
        inv2.save(update_fields=["reserved_quantity"])

        with self.assertRaises(ValidationError):
            deduct_stock(
                variant_quantities=[
                    (self.variant1.pk, Decimal("30")),
                    (self.variant2.pk, Decimal("40")),
                ],
                user=self.owner,
            )

        inv1 = self._inventory(self.variant1)
        self.assertEqual(inv1.quantity, Decimal("50.000"))
        self.assertEqual(inv1.reserved_quantity, Decimal("30.000"))
