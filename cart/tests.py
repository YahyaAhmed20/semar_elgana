
from decimal import Decimal
from .services import update_item_quantity, remove_item
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from .services import get_cart_summary
from accounts.models import User, UserRole
from catalog.models import Category, Product, ProductVariant
from django.urls import reverse
from django.test import Client
from .models import Cart, CartItem
from .services import add_item
from inventory.models import Inventory

class CartServiceTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            email="customer@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        self.category = Category.objects.create(
            name="زيوت",
            slug="oils",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="زيت محرك",
            category=self.category,
            slug="engine-oil",
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="عبوة 1 لتر",
            quantity_value=Decimal("1.000"),
            unit="لتر",
            sale_price=Decimal("150.00"),
            is_available=True,
        )
        
    def test_add_item_accepts_decimal_quantity(self):
        self.variant.unit = "kg"
        self.variant.sale_price = Decimal("40.00")
        self.variant.save(update_fields=["unit", "sale_price"])

        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.750",
        )

        self.assertEqual(item.quantity, Decimal("0.750"))

    def test_update_item_accepts_decimal_quantity(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=1,
        )

        updated_item = update_item_quantity(
            user=self.customer,
            item_id=item.pk,
            quantity="1.250",
        )

        self.assertEqual(
            updated_item.quantity,
            Decimal("1.250"),
        )

    def test_add_item_rejects_more_than_three_decimal_places(self):
        with self.assertRaises(ValidationError):
            add_item(
                user=self.customer,
                variant_id=self.variant.pk,
                quantity="0.7505",
            )

    def test_cart_summary_calculates_decimal_weight_total(self):
        self.variant.unit = "kg"
        self.variant.sale_price = Decimal("40.00")
        self.variant.save(update_fields=["unit", "sale_price"])

        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.750",
        )

        summary = get_cart_summary(user=self.customer)

        self.assertEqual(
            summary["subtotal"],
            Decimal("30.00"),
        )

    def test_cart_summary_rounds_line_total_to_two_places(self):
        self.variant.sale_price = Decimal("10.01")
        self.variant.save(update_fields=["sale_price"])

        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.335",
        )

        summary = get_cart_summary(user=self.customer)

        self.assertEqual(
            summary["available_items"][0].line_total,
            Decimal("3.35"),
        )

    def test_add_item_creates_active_cart(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        cart = Cart.objects.get(
            user=self.customer,
            status=Cart.Status.ACTIVE,
        )

        self.assertEqual(item.cart_id, cart.pk)
        self.assertEqual(item.quantity, 2)
        self.assertEqual(cart.items.count(), 1)

    def test_add_same_variant_increases_quantity(self):
        first_item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        second_item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=3,
        )

        self.assertEqual(first_item.pk, second_item.pk)
        self.assertEqual(second_item.quantity, 5)
        self.assertEqual(CartItem.objects.count(), 1)
        self.assertEqual(Cart.objects.count(), 1)

    def test_add_item_rejects_zero_quantity(self):
        with self.assertRaises(ValidationError):
            add_item(
                user=self.customer,
                variant_id=self.variant.pk,
                quantity=0,
            )

        self.assertEqual(Cart.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_add_item_rejects_unpublished_product(self):
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            add_item(
                user=self.customer,
                variant_id=self.variant.pk,
                quantity=1,
            )

        self.assertEqual(Cart.objects.count(), 0)

    def test_add_item_rejects_unavailable_variant(self):
        self.variant.is_available = False
        self.variant.save(update_fields=["is_available"])

        with self.assertRaises(ValidationError):
            add_item(
                user=self.customer,
                variant_id=self.variant.pk,
                quantity=1,
            )

        self.assertEqual(Cart.objects.count(), 0)

    def test_non_customer_cannot_add_item(self):
        owner = User.objects.create_user(
            email="owner@example.com",
            password="TestPassword123!",
            role=UserRole.STORE_OWNER,
        )

        with self.assertRaises(PermissionDenied):
            add_item(
                user=owner,
                variant_id=self.variant.pk,
                quantity=1,
            )

        self.assertEqual(Cart.objects.count(), 0)




    def test_update_item_quantity(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        updated_item = update_item_quantity(
            user=self.customer,
            item_id=item.pk,
            quantity=5,
        )

        self.assertEqual(updated_item.quantity, 5)

    def test_update_item_rejects_zero_quantity(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        with self.assertRaises(ValidationError):
            update_item_quantity(
                user=self.customer,
                item_id=item.pk,
                quantity=0,
            )

        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)

    def test_remove_item(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        result = remove_item(
            user=self.customer,
            item_id=item.pk,
        )

        self.assertTrue(result)
        self.assertFalse(
            CartItem.objects.filter(pk=item.pk).exists()
        )

   
    def test_customer_cannot_update_another_customers_item(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        another_customer = User.objects.create_user(
            email="another@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        # Give the second customer an active cart.
        add_item(
            user=another_customer,
            variant_id=self.variant.pk,
            quantity=1,
        )

        with self.assertRaises(PermissionDenied):
            update_item_quantity(
                user=another_customer,
                item_id=item.pk,
                quantity=5,
            )

        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)
        
        
        
        
    def test_get_cart_summary_calculates_subtotal(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=3,
        )

        summary = get_cart_summary(user=self.customer)

        self.assertEqual(summary["subtotal"], Decimal("450.00"))
        self.assertEqual(summary["available_quantity"], 3)
        self.assertEqual(len(summary["available_items"]), 1)
        self.assertEqual(len(summary["unavailable_items"]), 0)

    def test_get_cart_summary_excludes_unavailable_items(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        self.variant.is_available = False
        self.variant.save(update_fields=["is_available"])

        summary = get_cart_summary(user=self.customer)

        self.assertEqual(summary["subtotal"], Decimal("0.00"))
        self.assertEqual(summary["available_quantity"], 0)
        self.assertEqual(len(summary["available_items"]), 0)
        self.assertEqual(len(summary["unavailable_items"]), 1)
        self.assertIsNone(summary["unavailable_items"][0].unit_price)

    def test_get_cart_summary_for_empty_cart(self):
        summary = get_cart_summary(user=self.customer)

        self.assertIsNone(summary["cart"])
        self.assertEqual(summary["items"], [])
        self.assertEqual(summary["subtotal"], Decimal("0.00"))
        self.assertEqual(summary["available_quantity"], 0)
        
        
class CartViewTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            email="viewcustomer@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )

        self.owner = User.objects.create_user(
            email="viewowner@example.com",
            password="TestPassword123!",
            role=UserRole.STORE_OWNER,
        )

        self.category = Category.objects.create(
            name="زيوت",
            slug="view-oils",
            is_active=True,
        )

        self.product = Product.objects.create(
            name="زيت محرك",
            category=self.category,
            slug="view-engine-oil",
            is_active=True,
        )

        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="عبوة 1 لتر",
            quantity_value=Decimal("1.000"),
            unit="لتر",
            sale_price=Decimal("150.00"),
            is_available=True,
        )

        self.client = Client()

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse("cart:detail"))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_customer_can_view_cart(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("cart:detail"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "cart/cart_detail.html")
        self.assertEqual(response.context["subtotal"], Decimal("0.00"))

    def test_non_customer_cannot_view_cart(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("cart:detail"))

        self.assertEqual(response.status_code, 403)
        
        
    def test_customer_can_add_item_to_cart(self):
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("cart:add"),
            {
                "variant_id": self.variant.pk,
                "quantity": 2,
            },
        )

        self.assertRedirects(response, reverse("cart:detail"))

        item = CartItem.objects.get(
            cart__user=self.customer,
            variant=self.variant,
        )
        self.assertEqual(item.quantity, 2)

    def test_customer_can_update_cart_item(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("cart:update", args=[item.pk]),
            {"quantity": 5},
        )

        self.assertRedirects(response, reverse("cart:detail"))

        item.refresh_from_db()
        self.assertEqual(item.quantity, 5)

    def test_customer_can_remove_cart_item(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse("cart:remove", args=[item.pk]),
        )

        self.assertRedirects(response, reverse("cart:detail"))
        self.assertFalse(
            CartItem.objects.filter(pk=item.pk).exists()
        )

    def test_cart_add_rejects_get_request(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("cart:add"))

        self.assertEqual(response.status_code, 405)

    def test_cart_update_rejects_get_request(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse("cart:update", args=[item.pk])
        )

        self.assertEqual(response.status_code, 405)

    def test_cart_remove_rejects_get_request(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse("cart:remove", args=[item.pk])
        )

        self.assertEqual(response.status_code, 405)
        
        
        
    def test_cart_displays_available_product_and_checkout_link(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )
        self.client.force_login(self.customer)

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "زيت محرك")
        self.assertContains(response, "إتمام الطلب")
        self.assertContains(response, "300,00")

    def test_cart_hides_checkout_link_when_unavailable_items_exist(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=2,
        )

        self.variant.is_available = False
        self.variant.save(update_fields=["is_available"])
        self.client.force_login(self.customer)

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "منتجات غير متاحة")
        self.assertContains(response, "احذفها من السلة")
        self.assertNotContains(
            response,
            'href="/orders/checkout/"',
        )

    def test_empty_cart_displays_catalog_link(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("cart:detail"))

        self.assertContains(response, "سلة المشتريات فارغة")
        self.assertContains(response, "تصفح المنتجات")
        
        
        
    def test_cart_summary_warns_when_requested_quantity_exceeds_stock(self):
        self.variant.unit = "kg"
        self.variant.save(update_fields=["unit"])

        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("0.500"),
            low_stock_threshold=Decimal("0.200"),
        )

        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.750",
        )

        summary = get_cart_summary(user=self.customer)
        item = summary["available_items"][0]

        self.assertTrue(item.stock_warning)
        self.assertEqual(item.stock_quantity, Decimal("0.500"))
        self.assertEqual(len(summary["stock_warning_items"]), 1)

        # نقص المخزون لا يمنع الشراء.
        self.assertEqual(len(summary["available_items"]), 1)

    def test_cart_summary_does_not_warn_when_stock_is_sufficient(self):
        Inventory.objects.create(
            variant=self.variant,
            quantity=Decimal("2.000"),
            low_stock_threshold=Decimal("0.500"),
        )

        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.750",
        )

        summary = get_cart_summary(user=self.customer)
        item = summary["available_items"][0]

        self.assertFalse(item.stock_warning)
        self.assertEqual(item.stock_quantity, Decimal("2.000"))
        self.assertEqual(summary["stock_warning_items"], [])

    def test_cart_summary_does_not_warn_when_inventory_record_is_missing(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity="0.750",
        )

        summary = get_cart_summary(user=self.customer)
        item = summary["available_items"][0]

        self.assertIsNone(item.stock_quantity)
        self.assertFalse(item.stock_warning)
        self.assertEqual(summary["stock_warning_items"], [])


class CartStockWarningFlagTests(TestCase):
    TEST_STORAGES = {
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage"
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }

    def setUp(self):
        self.customer = User.objects.create_user(
            email="stockwarn@example.com",
            password="TestPassword123!",
            role=UserRole.CUSTOMER,
        )
        self.category = Category.objects.create(
            name="خضار",
            slug="veg-stockwarn",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="خيار",
            category=self.category,
            slug="cucumber-stockwarn",
            is_active=True,
        )
        self.variant = ProductVariant.objects.create(
            product=self.product,
            option_name="كيلو",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("10.00"),
            is_available=True,
        )
        Inventory.objects.create(
            variant=self.variant, quantity=Decimal("5.000")
        )

    def _render(self):
        from django.template.loader import render_to_string
        from django.test import RequestFactory

        summary = get_cart_summary(user=self.customer)
        request = RequestFactory().get("/cart/")
        request.user = self.customer
        html = render_to_string("cart/cart_detail.html", summary, request)
        return summary, html

    def test_has_stock_warning_true_when_exceeds_available(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=7,
        )
        summary = get_cart_summary(user=self.customer)
        self.assertTrue(summary["has_stock_warning"])
        self.assertEqual(len(summary["stock_warning_items"]), 1)

    def test_has_stock_warning_false_when_within_available(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=3,
        )
        summary = get_cart_summary(user=self.customer)
        self.assertFalse(summary["has_stock_warning"])
        self.assertEqual(summary["stock_warning_items"], [])

    @override_settings(STORAGES=TEST_STORAGES)
    def test_checkout_button_hidden_when_stock_warning(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=7,
        )
        summary, html = self._render()
        self.assertTrue(summary["has_stock_warning"])
        self.assertNotIn("/orders/checkout/", html)
        self.assertIn("تقليل الكمية", html)

    @override_settings(STORAGES=TEST_STORAGES)
    def test_checkout_button_shown_when_all_available(self):
        add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=3,
        )
        summary, html = self._render()
        self.assertFalse(summary["has_stock_warning"])
        self.assertIn("/orders/checkout/", html)

    @override_settings(STORAGES=TEST_STORAGES)
    def test_checkout_button_returns_after_fixing_quantity(self):
        item = add_item(
            user=self.customer,
            variant_id=self.variant.pk,
            quantity=7,
        )
        summary, html = self._render()
        self.assertNotIn("/orders/checkout/", html)

        update_item_quantity(
            user=self.customer,
            item_id=item.pk,
            quantity=4,
        )
        summary, html = self._render()
        self.assertFalse(summary["has_stock_warning"])
        self.assertIn("/orders/checkout/", html)