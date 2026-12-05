import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User, UserRole
from catalog.models import Category, Product, ProductVariant
from catalog.services import (
    create_product_with_details,
    update_product_with_details,
)
from catalog.templatetags.qty import qty


class QtyFilterTests(TestCase):

    def test_strips_trailing_zeros(self):
        self.assertEqual(qty(Decimal("10.000")), "10")
        self.assertEqual(qty(Decimal("1.000")), "1")
        self.assertEqual(qty(Decimal("0.500")), "0.5")
        self.assertEqual(qty(Decimal("1.250")), "1.25")
        self.assertEqual(qty(Decimal("0.000")), "0")

    def test_preserves_fractional_value(self):
        self.assertEqual(qty(Decimal("1.250")), "1.25")
        self.assertEqual(qty(Decimal("0.750")), "0.75")

    def test_non_numeric_and_none(self):
        self.assertEqual(qty("—"), "—")
        self.assertEqual(qty(None), "")


@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage"
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class ProductUnifiedFormTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email="catalog-owner@example.com",
            password="Semar-Owner-2026!Strong",
            role=UserRole.STORE_OWNER,
        )
        cls.category = Category.objects.create(
            name="خضار",
            slug="vegetables",
        )

    def test_create_with_details_saves_description_and_variant(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "طماطم",
                "category": self.category,
                "description": "طماطم طازجة من المزرعة",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[
                {
                    "option_name": "1kg",
                    "quantity_value": "1.000",
                    "unit": "kg",
                    "sale_price": "12.50",
                    "cost_price": None,
                    "is_available": True,
                    "display_order": 0,
                }
            ],
            images=[],
        )

        product.refresh_from_db()
        self.assertEqual(product.description, "طماطم طازجة من المزرعة")
        self.assertEqual(product.variants.count(), 1)
        self.assertTrue(product.variants.first().is_available)

    def test_update_does_not_lose_description(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "بطيخ",
                "category": self.category,
                "description": "بطيخ أحمر",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[],
            images=[],
        )

        update_product_with_details(
            user=self.owner,
            product_id=product.id,
            basic={
                "name": "بطيخ كبير",
                "description": "بطيخ أحمر مبرد",
                "is_active": False,
                "is_featured": True,
                "display_order": 1,
            },
        )

        product.refresh_from_db()
        self.assertEqual(product.name, "بطيخ كبير")
        self.assertEqual(product.description, "بطيخ أحمر مبرد")
        self.assertTrue(product.is_featured)

    def test_publish_requires_available_variant(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "خيار",
                "category": self.category,
                "description": "",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[],
            images=[],
        )

        with self.assertRaises(ValidationError):
            update_product_with_details(
                user=self.owner,
                product_id=product.id,
                basic={
                    "name": "خيار",
                    "description": "",
                    "is_active": True,
                    "is_featured": False,
                    "display_order": 0,
                },
            )

        product.refresh_from_db()
        self.assertFalse(product.is_active)
    def test_update_existing_variant_inline(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "ليمون",
                "category": self.category,
                "description": "ليمون طازج",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[
                {
                    "option_name": "1kg",
                    "quantity_value": "1.000",
                    "unit": "kg",
                    "sale_price": "8.00",
                    "cost_price": None,
                    "is_available": True,
                    "display_order": 0,
                }
            ],
            images=[],
        )

        variant = product.variants.first()

        update_product_with_details(
            user=self.owner,
            product_id=product.id,
            basic={
                "name": "ليمون",
                "description": "ليمون طازج",
                "is_active": False,
                "is_featured": False,
                "display_order": 0,
            },
            new_variants=[
                {
                    "variant_id": variant.id,
                    "option_name": "2kg",
                    "quantity_value": "2.000",
                    "unit": "kg",
                    "sale_price": "15.00",
                    "cost_price": None,
                    "is_available": True,
                    "display_order": 0,
                }
            ],
        )

        variant.refresh_from_db()
        self.assertEqual(product.variants.count(), 1)
        self.assertEqual(variant.option_name, "2kg")
        self.assertEqual(variant.sale_price, Decimal("15.00"))

    def test_existing_variant_row_has_no_remove_button(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "تفاح",
                "category": self.category,
                "description": "",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[
                {
                    "option_name": "1kg",
                    "quantity_value": "1.000",
                    "unit": "kg",
                    "sale_price": "10.00",
                    "cost_price": None,
                    "is_available": True,
                    "display_order": 0,
                }
            ],
            images=[],
        )

        self.client.force_login(self.owner)
        response = self.client.get(
            f"/manage/products/{product.id}/edit/"
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        rows = re.findall(r'<tr class="variant-row">.*?</tr>', html, re.S)
        existing = [row for row in rows if 'value="1kg"' in row]

        self.assertEqual(len(existing), 1)
        self.assertNotIn("remove-variant", existing[0])

        template = re.search(
            r'<template id="variant-row-template">.*?</template>',
            html,
            re.S,
        )
        self.assertIsNotNone(template)
        self.assertIn("remove-variant", template.group(0))

    def test_new_variant_row_has_remove_button_on_error(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "عنب",
                "category": self.category,
                "description": "",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[],
            images=[],
        )

        self.client.force_login(self.owner)
        response = self.client.post(
            f"/manage/products/{product.id}/edit/",
            {
                "name": "",
                "description": "عنب",
                "category": str(self.category.id),
                "display_order": "0",
                "variant_option_name": "3kg",
                "variant_quantity_value": "3.000",
                "variant_unit": "kg",
                "variant_sale_price": "30.00",
                "variant_display_order": "0",
                "variant_is_available": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        rows = re.findall(r'<tr class="variant-row">.*?</tr>', html, re.S)
        new_rows = [row for row in rows if 'value="3kg"' in row]

        self.assertEqual(len(new_rows), 1)
        self.assertIn("remove-variant", new_rows[0])

    def test_create_via_view_publishes_with_variant(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            "/manage/products/create/",
            {
                "name": "جزر",
                "slug": "",
                "category": str(self.category.id),
                "description": "جزر طازج",
                "display_order": "2",
                "is_featured": "on",
                "is_active": "on",
                "variant_option_name": "1kg",
                "variant_quantity_value": "1.000",
                "variant_unit": "kg",
                "variant_sale_price": "12.50",
                "variant_cost_price": "8.00",
                "variant_display_order": "3",
                "variant_is_available": "1",
            },
        )

        self.assertEqual(response.status_code, 302)

        product = Product.objects.get(name="جزر")
        self.assertTrue(product.is_active)
        self.assertTrue(product.is_featured)
        self.assertEqual(product.description, "جزر طازج")
        self.assertEqual(product.display_order, 2)
        self.assertEqual(product.category_id, self.category.id)

        self.assertEqual(product.variants.count(), 1)
        variant = product.variants.first()
        self.assertEqual(variant.option_name, "1kg")
        self.assertEqual(variant.quantity_value, Decimal("1.000"))
        self.assertEqual(variant.unit, "kg")
        self.assertEqual(variant.sale_price, Decimal("12.50"))
        self.assertEqual(variant.cost_price, Decimal("8.00"))
        self.assertEqual(variant.display_order, 3)
        self.assertTrue(variant.is_available)

    def test_reopen_edit_shows_variant_values(self):
        product = create_product_with_details(
            user=self.owner,
            basic={
                "name": "بطيخ",
                "category": self.category,
                "description": "",
                "is_featured": False,
                "display_order": 0,
                "slug": None,
            },
            variants=[
                {
                    "option_name": "5kg",
                    "quantity_value": "5.000",
                    "unit": "kg",
                    "sale_price": "25.00",
                    "cost_price": "20.00",
                    "is_available": True,
                    "display_order": 1,
                }
            ],
            images=[],
        )

        self.client.force_login(self.owner)
        response = self.client.get(
            f"/manage/products/{product.id}/edit/"
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        self.assertIn('value="5kg"', html)
        self.assertIn('value="5.000"', html)
        self.assertIn('value="kg"', html)
        self.assertIn('value="25.00"', html)
        self.assertIn('value="20.00"', html)
        self.assertIn('<option value="1" selected>متاح</option>', html)

    def test_create_draft_when_publish_unchecked(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            "/manage/products/create/",
            {
                "name": "خس",
                "category": str(self.category.id),
                "description": "",
                "display_order": "0",
                "variant_option_name": "1kg",
                "variant_quantity_value": "1.000",
                "variant_unit": "kg",
                "variant_sale_price": "5.00",
                "variant_display_order": "0",
                "variant_is_available": "1",
            },
        )

        self.assertEqual(response.status_code, 302)

        product = Product.objects.get(name="خس")
        self.assertFalse(product.is_active)
        self.assertEqual(product.variants.count(), 1)
        self.assertEqual(product.variants.first().option_name, "1kg")

    def test_invalid_publish_preserves_form_and_variants(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            "/manage/products/create/",
            {
                "name": "بصل",
                "category": str(self.category.id),
                "description": "بصل أحمر",
                "display_order": "0",
                "is_active": "on",
                "variant_option_name": "2kg",
                "variant_quantity_value": "2.000",
                "variant_unit": "kg",
                "variant_sale_price": "",
                "variant_display_order": "0",
                "variant_is_available": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        self.assertIn('value="بصل"', html)
        self.assertIn('value="2kg"', html)
        self.assertIn("بصل أحمر", html)
        self.assertFalse(
            Product.objects.filter(name="بصل").exists()
        )



@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage"
        },
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class ManagementFilterTests(TestCase):
    def setUp(self):
        from inventory.models import Inventory

        self.owner = User.objects.create_user(
            email="filter-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="filter-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.cat_a = Category.objects.create(
            name="خضار", slug="veg-filter", is_active=True
        )
        self.cat_b = Category.objects.create(
            name="فواكه", slug="fruit-filter", is_active=False
        )
        self.child = Category.objects.create(
            name="فرعي",
            slug="child-filter",
            parent=self.cat_a,
            is_active=True,
        )

        self.p_available = Product.objects.create(
            name="خيار", slug="cucumber-filter", category=self.cat_a, is_active=True
        )
        self.v_available = ProductVariant.objects.create(
            product=self.p_available,
            option_name="كيلو",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("10.00"),
            is_available=True,
        )
        Inventory.objects.create(
            variant=self.v_available, quantity=Decimal("5.000")
        )

        self.p_draft = Product.objects.create(
            name="بطيخ", slug="melon-filter", category=self.cat_b, is_active=False
        )
        ProductVariant.objects.create(
            product=self.p_draft,
            option_name="حبة",
            quantity_value=Decimal("1.000"),
            unit="حبة",
            sale_price=Decimal("20.00"),
            is_available=True,
        )

        self.p_out = Product.objects.create(
            name="ليمون", slug="lemon-filter", category=self.cat_a, is_active=True
        )
        v_out = ProductVariant.objects.create(
            product=self.p_out,
            option_name="كيلو",
            quantity_value=Decimal("1.000"),
            unit="kg",
            sale_price=Decimal("8.00"),
            is_available=True,
        )
        Inventory.objects.create(variant=v_out, quantity=Decimal("0.000"))

    def _client(self):
        from django.test import Client

        client = Client()
        client.force_login(self.owner)
        return client

    def _names(self, response):
        return set(response.context["products"].values_list("name", flat=True))

    def test_requires_owner(self):
        from django.test import Client

        client = Client()
        client.force_login(self.customer)
        response = client.get(reverse("catalog:manage_product_list"))
        self.assertEqual(response.status_code, 403)

    def test_search_by_name(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"q": "خيار"}
        )
        self.assertEqual(self._names(response), {"خيار"})

    def test_filter_by_category(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"category": self.cat_a.id}
        )
        self.assertEqual(self._names(response), {"خيار", "ليمون"})

    def test_filter_by_status(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"status": "draft"}
        )
        self.assertEqual(self._names(response), {"بطيخ"})

    def test_filter_stock_available(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"stock": "available"}
        )
        self.assertEqual(self._names(response), {"خيار"})

    def test_filter_stock_out(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"stock": "out"}
        )
        self.assertEqual(self._names(response), {"ليمون"})

    def test_filter_stock_unregistered(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"stock": "unregistered"}
        )
        self.assertEqual(self._names(response), {"بطيخ"})

    def test_combined_filters(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"),
            {"category": self.cat_a.id, "status": "active", "stock": "available"},
        )
        self.assertEqual(self._names(response), {"خيار"})

    def test_clear_filters_returns_all(self):
        response = self._client().get(reverse("catalog:manage_product_list"))
        self.assertEqual(len(self._names(response)), 3)

    def test_sort_by_name(self):
        response = self._client().get(
            reverse("catalog:manage_product_list"), {"sort": "name"}
        )
        names = list(response.context["products"].values_list("name", flat=True))
        self.assertEqual(names, sorted(names))

    def test_pagination(self):
        for i in range(21):
            Product.objects.create(
                name=f"منتج {i}",
                slug=f"product-page-{i}",
                category=self.cat_a,
                is_active=True,
            )
        client = self._client()
        page1 = client.get(reverse("catalog:manage_product_list"))
        self.assertEqual(len(page1.context["products"]), 20)
        page2 = client.get(
            reverse("catalog:manage_product_list"), {"page": 2}
        )
        self.assertEqual(len(page2.context["products"]), 4)

    def test_pagination_preserves_filters(self):
        for i in range(21):
            Product.objects.create(
                name=f"منتج {i}",
                slug=f"pf-{i}",
                category=self.cat_a,
                is_active=True,
            )
        client = self._client()

        page1 = client.get(
            reverse("catalog:manage_product_list"),
            {"category": self.cat_a.id, "status": "active"},
        )
        self.assertEqual(len(page1.context["products"]), 20)

        html = page1.content.decode()
        match = re.search(r'<a[^>]*href="([^"]*)"[^>]*>التالي</a>', html)
        self.assertIsNotNone(match, "next link not found in page 1")
        next_href = match.group(1)
        self.assertIn("page=2", next_href)
        self.assertIn("category=%d" % self.cat_a.id, next_href)
        self.assertIn("status=active", next_href)

        # Follow the exact extracted link (as a user clicking "التالي").
        next_url = reverse("catalog:manage_product_list") + next_href
        page2 = client.get(next_url)
        self.assertEqual(page2.status_code, 200)
        page2_items = page2.context["products"]
        self.assertEqual(len(page2_items), 3)
        self.assertTrue(
            all(p.category_id == self.cat_a.id for p in page2_items)
        )
        self.assertTrue(all(p.is_active for p in page2_items))

    def test_category_search(self):
        response = self._client().get(
            reverse("catalog:manage_category_list"), {"q": "خضار"}
        )
        names = set(response.context["categories"].values_list("name", flat=True))
        self.assertEqual(names, {"خضار"})

    def test_category_filter_parent(self):
        response = self._client().get(
            reverse("catalog:manage_category_list"), {"parent": "child"}
        )
        names = set(response.context["categories"].values_list("name", flat=True))
        self.assertEqual(names, {"فرعي"})

    def test_category_filter_active(self):
        response = self._client().get(
            reverse("catalog:manage_category_list"), {"active": "inactive"}
        )
        names = set(response.context["categories"].values_list("name", flat=True))
        self.assertEqual(names, {"فواكه"})
