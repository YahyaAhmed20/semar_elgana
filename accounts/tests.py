from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from .models import CustomerProfile, User, UserRole
from .services import update_customer_profile


class CustomerProfileServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = User.objects.create_user(
            email="profile-customer@example.com",
            password="Semar-Test-2026!Strong",
            role=UserRole.CUSTOMER,
        )
        cls.profile = CustomerProfile.objects.create(
            user=cls.customer,
            display_name="Original Name",
            phone="01012345678",
        )

        cls.store_owner = User.objects.create_user(
            email="profile-owner@example.com",
            password="Semar-Owner-2026!Strong",
            role=UserRole.STORE_OWNER,
        )

    def test_update_display_name_successfully(self):
        profile = update_customer_profile(
            user=self.customer,
            display_name="New Customer Name",
        )

        self.assertEqual(profile.display_name, "New Customer Name")
        self.assertEqual(profile.phone, "01012345678")

    def test_update_phone_successfully(self):
        profile = update_customer_profile(
            user=self.customer,
            phone="01123456789",
        )

        self.assertEqual(profile.phone, "01123456789")
        self.assertEqual(profile.display_name, "Original Name")

    def test_update_multiple_fields_successfully(self):
        profile = update_customer_profile(
            user=self.customer,
            display_name="Updated Name",
            phone="01234567890",
        )

        self.assertEqual(profile.display_name, "Updated Name")
        self.assertEqual(profile.phone, "01234567890")

    def test_input_strings_are_trimmed(self):
        profile = update_customer_profile(
            user=self.customer,
            display_name="  Updated Name  ",
            phone="  01098765432  ",
        )

        self.assertEqual(profile.display_name, "Updated Name")
        self.assertEqual(profile.phone, "01098765432")

    def test_unauthenticated_user_is_rejected(self):
        user = AnonymousUser()

        with self.assertRaises(PermissionDenied):
            update_customer_profile(
                user=user,
                display_name="New Name",
            )

    def test_non_customer_is_rejected(self):
        with self.assertRaises(PermissionDenied):
            update_customer_profile(
                user=self.store_owner,
                display_name="New Name",
            )

    def test_protected_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            update_customer_profile(
                user=self.customer,
                email="new@example.com",
            )

    def test_empty_update_is_rejected(self):
        with self.assertRaises(ValidationError):
            update_customer_profile(user=self.customer)

    def test_non_string_value_is_rejected(self):
        with self.assertRaises(ValidationError):
            update_customer_profile(
                user=self.customer,
                phone=123456789,
            )

    def test_display_name_max_length_is_enforced(self):
        with self.assertRaises(ValidationError):
            update_customer_profile(
                user=self.customer,
                display_name="A" * 151,
            )

    def test_phone_max_length_is_enforced(self):
        with self.assertRaises(ValidationError):
            update_customer_profile(
                user=self.customer,
                phone="1" * 31,
            )

    def test_missing_profile_is_rejected(self):
        self.profile.delete()

        with self.assertRaises(ValidationError):
            update_customer_profile(
                user=self.customer,
                display_name="New Name",
            )

    def test_display_name_updates_user_first_name(self):
        profile = update_customer_profile(
            user=self.customer,
            display_name="Synchronized Name",
        )

        self.customer.refresh_from_db()
        profile.refresh_from_db()

        self.assertEqual(profile.display_name, "Synchronized Name")
        self.assertEqual(self.customer.first_name, "Synchronized Name")

    def test_phone_update_does_not_change_user_first_name(self):
        original_name = self.customer.first_name

        update_customer_profile(
            user=self.customer,
            phone="01123456789",
        )

        self.customer.refresh_from_db()

        self.assertEqual(self.customer.first_name, original_name)