
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from accounts.models import User, UserRole
from accounts.services import create_customer
from delivery.models import DeliveryZone

from .models import Address
from .services import (
    create_address,
    update_address,
    set_default_address,
    deactivate_address,
)


class AddressServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = create_customer(
            email="customer1@example.com",
            password="Semar-Test-2026!Strong",
            display_name="Test Customer",
        )

        cls.other_customer = create_customer(
            email="customer2@example.com",
            password="Semar-Test-2026!Strong",
            display_name="Other Customer",
        )

        cls.store_owner = User.objects.create_user(
            email="owner@example.com",
            password="Semar-Owner-2026!Strong",
            role=UserRole.STORE_OWNER,
        )

        cls.active_zone = DeliveryZone.objects.create(
            name="Test Zone",
            delivery_fee="25.00",
            minimum_order="100.00",
            estimated_delivery_minutes=30,
        )

        cls.second_zone = DeliveryZone.objects.create(
            name="Second Test Zone",
            delivery_fee="35.00",
        )

    def create_test_address(self, user=None, **overrides):
        data = {
            "recipient_name": "Test Recipient",
            "phone": "01012345678",
            "delivery_zone": self.active_zone,
            "address_details": "Test address details",
            "landmark": "Near test landmark",
            "is_default": False,
        }
        data.update(overrides)

        return create_address(
            user=user or self.customer,
            **data,
        )

    def test_create_address_successfully(self):
        address = self.create_test_address()

        self.assertEqual(address.user, self.customer)
        self.assertEqual(address.delivery_zone, self.active_zone)
        self.assertEqual(address.recipient_name, "Test Recipient")
        self.assertTrue(address.is_active)
        self.assertFalse(address.is_default)

    def test_create_default_address(self):
        address = self.create_test_address(is_default=True)

        self.assertTrue(address.is_default)
        self.assertEqual(
            Address.objects.filter(
                user=self.customer,
                is_default=True,
            ).count(),
            1,
        )

    def test_creating_new_default_replaces_previous_default(self):
        first = self.create_test_address(is_default=True)
        second = self.create_test_address(
            recipient_name="Second Recipient",
            is_default=True,
        )

        first.refresh_from_db()
        second.refresh_from_db()

        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

    def test_set_default_address(self):
        first = self.create_test_address(is_default=True)
        second = self.create_test_address()

        result = set_default_address(
            user=self.customer,
            address_id=second.pk,
        )

        first.refresh_from_db()

        self.assertFalse(first.is_default)
        self.assertTrue(result.is_default)

    def test_update_address_successfully(self):
        address = self.create_test_address()

        updated = update_address(
            user=self.customer,
            address_id=address.pk,
            recipient_name="Updated Recipient",
            phone="01198765432",
            delivery_zone=self.second_zone,
        )

        self.assertEqual(updated.recipient_name, "Updated Recipient")
        self.assertEqual(updated.phone, "01198765432")
        self.assertEqual(updated.delivery_zone, self.second_zone)

    def test_customer_cannot_update_another_customers_address(self):
        address = self.create_test_address(user=self.other_customer)

        with self.assertRaises(PermissionDenied):
            update_address(
                user=self.customer,
                address_id=address.pk,
                recipient_name="Unauthorized Update",
            )

    def test_customer_cannot_deactivate_another_customers_address(self):
        address = self.create_test_address(user=self.other_customer)

        with self.assertRaises(PermissionDenied):
            deactivate_address(
                user=self.customer,
                address_id=address.pk,
            )

    def test_non_customer_cannot_create_address(self):
        with self.assertRaises(PermissionDenied):
            self.create_test_address(user=self.store_owner)

    def test_inactive_delivery_zone_is_rejected(self):
        self.active_zone.is_active = False
        self.active_zone.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            self.create_test_address()

    def test_invalid_boolean_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_test_address(is_default="false")

    def test_update_rejects_invalid_boolean(self):
        address = self.create_test_address()

        with self.assertRaises(ValidationError):
            update_address(
                user=self.customer,
                address_id=address.pk,
                is_default="false",
            )

    def test_deactivate_address(self):
        address = self.create_test_address(is_default=True)

        result = deactivate_address(
            user=self.customer,
            address_id=address.pk,
        )

        self.assertFalse(result.is_active)
        self.assertFalse(result.is_default)

        address.refresh_from_db()
        self.assertFalse(address.is_active)
        self.assertFalse(address.is_default)

    def test_inactive_address_cannot_be_set_as_default(self):
        address = self.create_test_address()
        address.is_active = False
        address.save(update_fields=["is_active"])

        with self.assertRaises(PermissionDenied):
            set_default_address(
                user=self.customer,
                address_id=address.pk,
            )

    def test_user_cannot_modify_protected_fields(self):
        address = self.create_test_address()

        with self.assertRaises(ValidationError):
            update_address(
                user=self.customer,
                address_id=address.pk,
                is_active=False,
            )




class AddressViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = create_customer(
            email="viewcustomer@example.com",
            password="Semar-Test-2026!Strong",
            display_name="View Customer",
        )

        cls.other_customer = create_customer(
            email="viewother@example.com",
            password="Semar-Test-2026!Strong",
            display_name="Other View Customer",
        )

        cls.store_owner = User.objects.create_user(
            email="viewowner@example.com",
            password="Semar-Owner-2026!Strong",
            role=UserRole.STORE_OWNER,
        )

        cls.zone = DeliveryZone.objects.create(
            name="View Test Zone",
            delivery_fee="20.00",
        )

    def setUp(self):
        self.client.force_login(self.customer)

    def create_test_address(self, user=None, **overrides):
        data = {
            "recipient_name": "View Recipient",
            "phone": "01012345678",
            "delivery_zone": self.zone,
            "address_details": "View test address",
            "landmark": "Near the station",
            "is_default": False,
        }
        data.update(overrides)

        return create_address(
            user=user or self.customer,
            **data,
        )

    def test_customer_can_view_own_addresses(self):
        address = self.create_test_address()

        response = self.client.get(
            reverse("customers:list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, address.recipient_name)

    def test_customer_cannot_view_other_customers_addresses(self):
        self.create_test_address(user=self.other_customer)

        response = self.client.get(
            reverse("customers:list")
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Other Recipient")

    def test_anonymous_user_is_redirected(self):
        self.client.logout()

        response = self.client.get(
            reverse("customers:list")
        )

        self.assertEqual(response.status_code, 302)

    def test_non_customer_cannot_access_address_list(self):
        self.client.force_login(self.store_owner)

        response = self.client.get(
            reverse("customers:list")
        )

        self.assertEqual(response.status_code, 403)

    def test_customer_can_open_create_form(self):
        response = self.client.get(
            reverse("customers:create")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "recipient_name")

    def test_customer_can_create_address(self):
        response = self.client.post(
            reverse("customers:create"),
            {
                "recipient_name": "New Recipient",
                "phone": "01011112222",
                "delivery_zone_id": self.zone.pk,
                "address_details": "New address details",
                "landmark": "Near the mall",
                "is_default": "on",
            },
        )

        self.assertRedirects(
            response,
            reverse("customers:list"),
        )

        address = Address.objects.get(
            user=self.customer,
            recipient_name="New Recipient",
        )

        self.assertEqual(address.delivery_zone, self.zone)
        self.assertTrue(address.is_default)

    def test_create_rejects_invalid_delivery_zone(self):
        response = self.client.post(
            reverse("customers:create"),
            {
                "recipient_name": "Invalid Zone Recipient",
                "phone": "01011112222",
                "delivery_zone_id": "999999",
                "address_details": "Test address",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid Zone Recipient")
        self.assertFalse(
            Address.objects.filter(
                user=self.customer,
                recipient_name="Invalid Zone Recipient",
            ).exists()
        )

    def test_customer_can_update_own_address(self):
        address = self.create_test_address()

        response = self.client.post(
            reverse(
                "customers:update",
                args=[address.pk],
            ),
            {
                "recipient_name": "Updated Through View",
                "phone": "01112345678",
                "delivery_zone_id": self.zone.pk,
                "address_details": "Updated address details",
                "landmark": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("customers:list"),
        )

        address.refresh_from_db()
        self.assertEqual(
            address.recipient_name,
            "Updated Through View",
        )

    def test_customer_cannot_update_another_customers_address(self):
        address = self.create_test_address(
            user=self.other_customer,
        )

        response = self.client.get(
            reverse(
                "customers:update",
                args=[address.pk],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_customer_can_set_default_address(self):
        first = self.create_test_address(is_default=True)
        second = self.create_test_address(
            recipient_name="Second View Address",
        )

        response = self.client.post(
            reverse(
                "customers:set_default",
                args=[second.pk],
            )
        )

        self.assertRedirects(
            response,
            reverse("customers:list"),
        )

        first.refresh_from_db()
        second.refresh_from_db()

        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

    def test_customer_can_deactivate_address(self):
        address = self.create_test_address(is_default=True)

        response = self.client.post(
            reverse(
                "customers:deactivate",
                args=[address.pk],
            )
        )

        self.assertRedirects(
            response,
            reverse("customers:list"),
        )

        address.refresh_from_db()

        self.assertFalse(address.is_active)
        self.assertFalse(address.is_default)

    def test_set_default_requires_post(self):
        address = self.create_test_address()

        response = self.client.get(
            reverse(
                "customers:set_default",
                args=[address.pk],
            )
        )

        self.assertEqual(response.status_code, 405)

    def test_deactivate_requires_post(self):
        address = self.create_test_address()

        response = self.client.get(
            reverse(
                "customers:deactivate",
                args=[address.pk],
            )
        )

        self.assertEqual(response.status_code, 405)




    def test_setting_inactive_address_as_default_does_not_crash(self):
        address = self.create_test_address()
        address.is_active = False
        address.save(update_fields=["is_active"])

        response = self.client.post(
            reverse(
                "customers:set_default",
                args=[address.pk],
            )
        )

        self.assertRedirects(
            response,
            reverse("customers:list"),
        )

        address.refresh_from_db()
        self.assertFalse(address.is_default)
        self.assertFalse(address.is_active)