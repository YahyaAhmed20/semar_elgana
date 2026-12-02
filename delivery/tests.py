
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from accounts.models import User, UserRole
from accounts.services import create_customer

from .models import DeliveryZone
from .services import (
    create_delivery_zone,
    update_delivery_zone,
    activate_delivery_zone,
    deactivate_delivery_zone,
    set_delivery_zone_active,

)


class DeliveryZoneServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.store_owner = User.objects.create_user(
            email="owner@example.com",
            password="Semar-Owner-2026!Strong",
            role=UserRole.STORE_OWNER,
        )

        cls.customer = create_customer(
            email="customer@example.com",
            password="Semar-Test-2026!Strong",
        )

        cls.staff = User.objects.create_user(
            email="staff@example.com",
            password="Semar-Staff-2026!Strong",
            role=UserRole.STAFF,
        )

        cls.zone = DeliveryZone.objects.create(
            name="Test Zone",
            delivery_fee="25.00",
            minimum_order="100.00",
            estimated_delivery_minutes=30,
        )

    def test_owner_can_create_delivery_zone(self):
        zone = create_delivery_zone(
            user=self.store_owner,
            name="  New Zone  ",
            delivery_fee="35.00",
            minimum_order="150.00",
            estimated_delivery_minutes=45,
        )

        self.assertEqual(zone.name, "New Zone")
        self.assertEqual(zone.delivery_fee, 35)
        self.assertEqual(zone.minimum_order, 150)
        self.assertEqual(zone.estimated_delivery_minutes, 45)
        self.assertTrue(zone.is_active)

    def test_owner_can_create_zone_without_optional_fields(self):
        zone = create_delivery_zone(
            user=self.store_owner,
            name="Basic Zone",
            delivery_fee="20.00",
        )

        self.assertIsNone(zone.minimum_order)
        self.assertIsNone(zone.estimated_delivery_minutes)

    def test_non_owner_cannot_create_delivery_zone(self):
        with self.assertRaises(PermissionDenied):
            create_delivery_zone(
                user=self.customer,
                name="Unauthorized Zone",
                delivery_fee="20.00",
            )

    def test_staff_cannot_create_delivery_zone(self):
        with self.assertRaises(PermissionDenied):
            create_delivery_zone(
                user=self.staff,
                name="Staff Zone",
                delivery_fee="20.00",
            )

    def test_anonymous_user_cannot_create_delivery_zone(self):
        with self.assertRaises(PermissionDenied):
            create_delivery_zone(
                user=None,
                name="Anonymous Zone",
                delivery_fee="20.00",
            )

    def test_create_rejects_empty_name(self):
        with self.assertRaises(ValidationError):
            create_delivery_zone(
                user=self.store_owner,
                name="   ",
                delivery_fee="20.00",
            )

    def test_create_rejects_negative_delivery_fee(self):
        with self.assertRaises(ValidationError):
            create_delivery_zone(
                user=self.store_owner,
                name="Invalid Fee Zone",
                delivery_fee="-10.00",
            )

    def test_create_rejects_negative_minimum_order(self):
        with self.assertRaises(ValidationError):
            create_delivery_zone(
                user=self.store_owner,
                name="Invalid Minimum Zone",
                delivery_fee="20.00",
                minimum_order="-5.00",
            )

    def test_create_rejects_float_money_values(self):
        with self.assertRaises(ValidationError):
            create_delivery_zone(
                user=self.store_owner,
                name="Float Zone",
                delivery_fee=20.5,
            )

    def test_owner_can_update_delivery_zone(self):
        updated = update_delivery_zone(
            user=self.store_owner,
            zone_id=self.zone.pk,
            name="Updated Zone",
            delivery_fee="40.00",
            minimum_order="200.00",
            estimated_delivery_minutes=60,
        )

        self.assertEqual(updated.name, "Updated Zone")
        self.assertEqual(updated.delivery_fee, 40)
        self.assertEqual(updated.minimum_order, 200)
        self.assertEqual(updated.estimated_delivery_minutes, 60)

    def test_update_rejects_unsupported_fields(self):
        with self.assertRaises(ValidationError):
            update_delivery_zone(
                user=self.store_owner,
                zone_id=self.zone.pk,
                is_active=False,
            )

    def test_update_rejects_empty_changes(self):
        with self.assertRaises(ValidationError):
            update_delivery_zone(
                user=self.store_owner,
                zone_id=self.zone.pk,
            )

    def test_non_owner_cannot_update_delivery_zone(self):
        with self.assertRaises(PermissionDenied):
            update_delivery_zone(
                user=self.staff,
                zone_id=self.zone.pk,
                name="Unauthorized Update",
            )

    def test_update_rejects_duplicate_zone_name(self):
        DeliveryZone.objects.create(
            name="Another Zone",
            delivery_fee="10.00",
        )

        with self.assertRaises(ValidationError):
            update_delivery_zone(
                user=self.store_owner,
                zone_id=self.zone.pk,
                name="Another Zone",
            )

    def test_owner_can_deactivate_delivery_zone(self):
        zone = deactivate_delivery_zone(
            user=self.store_owner,
            zone_id=self.zone.pk,
        )

        self.assertFalse(zone.is_active)

    def test_owner_can_activate_delivery_zone(self):
        self.zone.is_active = False
        self.zone.save(update_fields=["is_active"])

        zone = activate_delivery_zone(
            user=self.store_owner,
            zone_id=self.zone.pk,
        )

        self.assertTrue(zone.is_active)

    
    def test_status_change_rejects_non_boolean_value(self):
        with self.assertRaises(ValidationError):
            set_delivery_zone_active(
                user=self.store_owner,
                zone_id=self.zone.pk,
                is_active="false",
            )

    def test_non_owner_cannot_change_zone_status(self):
        with self.assertRaises(PermissionDenied):
            deactivate_delivery_zone(
                user=self.staff,
                zone_id=self.zone.pk,
            )

    def test_status_change_rejects_unknown_zone(self):
        with self.assertRaises(ValidationError):
            deactivate_delivery_zone(
                user=self.store_owner,
                zone_id=999999,
            )


        # Delivery Zone Views Tests

    def test_owner_can_view_delivery_zone_list(self):
        self.client.force_login(self.store_owner)

        response = self.client.get(reverse("delivery:list"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_manage"])
        self.assertContains(response, self.zone.name)

    def test_staff_can_view_delivery_zone_list(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("delivery:list"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_manage"])
        self.assertContains(response, self.zone.name)

    def test_customer_cannot_view_delivery_zone_list(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("delivery:list"))

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_is_redirected_from_zone_list(self):
        response = self.client.get(reverse("delivery:list"))

        self.assertEqual(response.status_code, 302)

    def test_owner_can_open_create_zone_page(self):
        self.client.force_login(self.store_owner)

        response = self.client.get(reverse("delivery:create"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "delivery/zone_form.html")

    def test_owner_can_create_zone_through_view(self):
        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:create"),
            {
                "name": "View Created Zone",
                "delivery_fee": "30.00",
                "minimum_order": "100.00",
                "estimated_delivery_minutes": "40",
            },
        )

        self.assertRedirects(response, reverse("delivery:list"))
        self.assertTrue(
            DeliveryZone.objects.filter(name="View Created Zone").exists()
        )

    def test_create_view_preserves_invalid_form_data(self):
        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:create"),
            {
                "name": "Invalid Zone",
                "delivery_fee": "-10.00",
                "minimum_order": "",
                "estimated_delivery_minutes": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form_data"]["name"],
            "Invalid Zone",
        )
        self.assertContains(response, "Invalid Zone")

    def test_staff_cannot_open_create_zone_page(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("delivery:create"))

        self.assertEqual(response.status_code, 403)

    def test_owner_can_open_update_zone_page(self):
        self.client.force_login(self.store_owner)

        response = self.client.get(
            reverse("delivery:update", args=[self.zone.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "delivery/zone_form.html")
        self.assertEqual(response.context["zone"], self.zone)

    def test_owner_can_update_zone_through_view(self):
        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:update", args=[self.zone.pk]),
            {
                "name": "Updated Through View",
                "delivery_fee": "45.00",
                "minimum_order": "150.00",
                "estimated_delivery_minutes": "50",
            },
        )

        self.assertRedirects(response, reverse("delivery:list"))

        self.zone.refresh_from_db()
        self.assertEqual(self.zone.name, "Updated Through View")
        self.assertEqual(self.zone.delivery_fee, 45)

    def test_update_view_preserves_invalid_form_data(self):
        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:update", args=[self.zone.pk]),
            {
                "name": "Attempted Update",
                "delivery_fee": "-5.00",
                "minimum_order": "",
                "estimated_delivery_minutes": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form_data"]["name"],
            "Attempted Update",
        )

    def test_owner_can_deactivate_zone_through_view(self):
        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:deactivate", args=[self.zone.pk])
        )

        self.assertRedirects(response, reverse("delivery:list"))

        self.zone.refresh_from_db()
        self.assertFalse(self.zone.is_active)

    def test_owner_can_activate_zone_through_view(self):
        self.zone.is_active = False
        self.zone.save(update_fields=["is_active"])

        self.client.force_login(self.store_owner)

        response = self.client.post(
            reverse("delivery:activate", args=[self.zone.pk])
        )

        self.assertRedirects(response, reverse("delivery:list"))

        self.zone.refresh_from_db()
        self.assertTrue(self.zone.is_active)

    def test_zone_status_cannot_be_changed_with_get(self):
        self.client.force_login(self.store_owner)

        response = self.client.get(
            reverse("delivery:deactivate", args=[self.zone.pk])
        )

        self.assertEqual(response.status_code, 405)

    def test_staff_cannot_change_zone_status_through_view(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("delivery:deactivate", args=[self.zone.pk])
        )

        self.assertEqual(response.status_code, 403)