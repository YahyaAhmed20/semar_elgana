from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole

from .models import StoreSettings
from .selectors import get_active_store_settings
from .services import get_store_settings, update_store_settings

User = get_user_model()


class StoreSettingsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="settings-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.customer = User.objects.create_user(
            email="settings-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def test_get_creates_single_settings(self):
        first = get_store_settings()
        second = get_store_settings()

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(StoreSettings.objects.count(), 1)
        self.assertEqual(
            get_active_store_settings().pk,
            first.pk,
        )

    def test_only_one_active_settings_allowed(self):
        get_store_settings()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StoreSettings.objects.create(
                    store_name="Second",
                    is_active=True,
                )

    def test_update_settings(self):
        get_store_settings()

        updated = update_store_settings(
            actor=self.owner,
            store_name="Ù…ØªØ¬Ø± Ø¬Ø¯ÙŠØ¯",
            accepts_orders=False,
            primary_color="#123456",
        )

        self.assertEqual(updated.store_name, "Ù…ØªØ¬Ø± Ø¬Ø¯ÙŠØ¯")
        self.assertFalse(updated.accepts_orders)
        self.assertEqual(updated.primary_color, "#123456")

    def test_invalid_values_rejected(self):
        get_store_settings()

        with self.assertRaises(ValidationError):
            update_store_settings(actor=self.owner, store_name="   ")

        with self.assertRaises(ValidationError):
            update_store_settings(
                actor=self.owner,
                primary_color="red",
            )

        with self.assertRaises(ValidationError):
            update_store_settings(
                actor=self.owner,
                email="not-an-email",
            )

        with self.assertRaises(ValidationError):
            update_store_settings(actor=self.owner, unknown_field="x")

    def test_non_owner_cannot_update(self):
        get_store_settings()

        with self.assertRaises(PermissionDenied):
            update_store_settings(
                actor=self.customer,
                store_name="X",
            )

    def test_accepts_orders_toggle(self):
        settings = get_store_settings()

        self.assertTrue(settings.accepts_orders)

        updated = update_store_settings(
            actor=self.owner,
            accepts_orders=False,
        )

        self.assertFalse(updated.accepts_orders)

    def test_concurrent_creation_is_safe(self):
        existing = StoreSettings.objects.create(
            store_name="Existing",
            is_active=True,
        )

        class _EmptyQuerySet:
            def first(self):
                return None

        with patch.object(
            StoreSettings.objects,
            "filter",
            return_value=_EmptyQuerySet(),
        ):
            with patch.object(
                StoreSettings.objects,
                "get_or_create",
                side_effect=IntegrityError,
            ):
                result = get_store_settings()

        self.assertEqual(result.pk, existing.pk)
        self.assertEqual(StoreSettings.objects.count(), 1)

    def test_accepts_orders_rejects_non_bool(self):
        get_store_settings()

        with self.assertRaises(ValidationError):
            update_store_settings(
                actor=self.owner,
                accepts_orders="false",
            )

    def test_accepts_orders_accepts_bool(self):
        get_store_settings()

        updated_false = update_store_settings(
            actor=self.owner,
            accepts_orders=False,
        )
        self.assertFalse(updated_false.accepts_orders)

        updated_true = update_store_settings(
            actor=self.owner,
            accepts_orders=True,
        )
        self.assertTrue(updated_true.accepts_orders)


class StoreSettingsViewsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="settings-view-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="settings-view-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def test_public_read_without_login(self):
        settings = get_store_settings()

        with patch("store_settings.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(
                reverse("store_settings:public")
            )

        self.assertEqual(response.status_code, 200)
        context = mock_render.call_args.args[2]
        public_settings = context["settings"]
        self.assertEqual(
            public_settings["store_name"],
            settings.store_name,
        )
        self.assertNotIn("is_active", public_settings)
        self.assertNotIn("created_at", public_settings)
        self.assertNotIn("updated_at", public_settings)

    def test_edit_requires_login(self):
        response = self.client.get(reverse("store_settings:edit"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_edit_requires_owner(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("store_settings:edit"))
        self.assertEqual(response.status_code, 403)

    def test_owner_can_update(self):
        get_store_settings()

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("store_settings:edit"),
            {
                "store_name": "متجر جديد",
                "phone": "01000000000",
                "email": "shop@example.com",
                "address": "عنوان",
                "working_hours": "9-5",
                "policies": "سياسة",
                "primary_color": "#123456",
                "secondary_color": "#654321",
                "accepts_orders": "1",
            },
        )

        self.assertEqual(response.status_code, 302)

        settings = get_active_store_settings()
        self.assertEqual(settings.store_name, "متجر جديد")
        self.assertEqual(settings.primary_color, "#123456")
        self.assertTrue(settings.accepts_orders)

    def test_accepts_orders_toggle_off(self):
        settings = get_store_settings()
        self.assertTrue(settings.accepts_orders)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("store_settings:edit"),
            {"settings_form": "1", "store_name": "متجر"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(get_active_store_settings().accepts_orders)

    def test_partial_post_does_not_change_accepts_orders(self):
        settings = get_store_settings()
        self.assertTrue(settings.accepts_orders)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("store_settings:edit"),
            {"store_name": "تعديل جزئي"},
        )

        self.assertEqual(response.status_code, 302)

        settings.refresh_from_db()
        self.assertEqual(settings.store_name, "تعديل جزئي")
        self.assertTrue(settings.accepts_orders)

    def test_invalid_post_no_change(self):
        settings = get_store_settings()
        original_name = settings.store_name

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("store_settings:edit"),
            {
                "store_name": "آخر",
                "primary_color": "red",
            },
        )

        self.assertEqual(response.status_code, 302)

        settings.refresh_from_db()
        self.assertEqual(settings.store_name, original_name)

    def test_is_active_not_changed_via_post(self):
        settings = get_store_settings()
        self.assertTrue(settings.is_active)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("store_settings:edit"),
            {
                "store_name": "متجر",
                "is_active": "0",
                "created_at": "2000-01-01",
            },
        )

        self.assertEqual(response.status_code, 302)

        settings.refresh_from_db()
        self.assertTrue(settings.is_active)

    def test_get_does_not_mutate(self):
        settings = get_store_settings()
        original_name = settings.store_name

        self.client.force_login(self.owner)
        with patch("store_settings.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(reverse("store_settings:edit"))

        self.assertEqual(response.status_code, 200)

        settings.refresh_from_db()
        self.assertEqual(settings.store_name, original_name)

    def test_view_calls_service_with_actor(self):
        get_store_settings()

        self.client.force_login(self.owner)
        with patch(
            "store_settings.views.update_store_settings"
        ) as mock_update:
            response = self.client.post(
                reverse("store_settings:edit"),
                {
                    "store_name": "منظم",
                    "accepts_orders": "1",
                },
            )

        self.assertEqual(response.status_code, 302)
        mock_update.assert_called_once()

        _, kwargs = mock_update.call_args
        self.assertEqual(kwargs["actor"], self.owner)
        self.assertEqual(kwargs["store_name"], "منظم")
        self.assertTrue(kwargs["accepts_orders"])
        self.assertNotIn("is_active", kwargs)
        self.assertNotIn("created_at", kwargs)
        self.assertNotIn("updated_at", kwargs)
