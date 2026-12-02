from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import UserRole

from .models import AuditLog
from .selectors import get_audit_logs
from .services import record_audit, sanitize_summary

User = get_user_model()


class AuditLogTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="audit-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.staff = User.objects.create_user(
            email="audit-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )

    def test_record_audit_creates_log(self):
        log = record_audit(
            actor=self.staff,
            action=AuditLog.Action.STATUS_CHANGE,
            entity="orders.Order",
            entity_id=5,
            summary="تغيير الحالة إلى confirmed",
            ip_address="127.0.0.1",
        )

        self.assertEqual(log.actor, self.staff)
        self.assertEqual(log.entity, "orders.Order")
        self.assertEqual(log.entity_id, "5")
        self.assertEqual(log.ip_address, "127.0.0.1")
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_record_audit_allows_null_actor(self):
        log = record_audit(
            actor=None,
            action=AuditLog.Action.OTHER,
            entity="system",
        )

        self.assertIsNone(log.actor)

    def test_secrets_are_redacted(self):
        summary = (
            "password=Secret123 token=abc123 "
            "api_key=XYZ card=4111111111111111"
        )

        log = record_audit(
            actor=self.owner,
            action=AuditLog.Action.UPDATE,
            entity="accounts.User",
            entity_id=1,
            summary=summary,
        )

        self.assertNotIn("Secret123", log.summary)
        self.assertNotIn("abc123", log.summary)
        self.assertNotIn("XYZ", log.summary)
        self.assertNotIn("4111111111111111", log.summary)
        self.assertIn("[REDACTED]", log.summary)

    def test_sanitize_summary_helper(self):
        self.assertEqual(
            sanitize_summary("token=live_token"),
            "token: [REDACTED]",
        )
        self.assertEqual(sanitize_summary(""), "")

    def test_selector_returns_latest_first(self):
        first = record_audit(
            actor=self.staff,
            action=AuditLog.Action.CREATE,
            entity="orders.Order",
            entity_id=1,
        )
        second = record_audit(
            actor=self.staff,
            action=AuditLog.Action.UPDATE,
            entity="orders.Order",
            entity_id=1,
        )

        logs = list(get_audit_logs())

        self.assertEqual(logs[0].pk, second.pk)
        self.assertEqual(logs[1].pk, first.pk)


class AuditAdminTests(TestCase):

    def test_admin_is_read_only(self):
        from django.contrib import admin as django_admin
        from django.test import RequestFactory

        from .admin import AuditLogAdmin

        model_admin = AuditLogAdmin(AuditLog, django_admin.site)

        request = RequestFactory().get("/")
        request.user = User.objects.create_user(
            email="audit-admin@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))
        self.assertTrue(model_admin.has_view_permission(request))


class AuditSanitizeTests(TestCase):

    def test_json_secrets_redacted(self):
        payload = (
            '{"username": "ahmed", "password": "Secret1", '
            '"token": "tok_123", "api_key": "KEY-9", '
            '"nested": {"secret": "s3", "cvv": "123"}}'
        )

        clean = sanitize_summary(payload)

        for value in ("Secret1", "tok_123", "KEY-9", "s3", "123"):
            self.assertNotIn(value, clean)

        self.assertIn("ahmed", clean)
        self.assertIn("[REDACTED]", clean)

    def test_bearer_and_authorization_redacted(self):
        clean = sanitize_summary(
            "Authorization: Bearer abc.def.ghi api_key=ZZZ"
        )

        self.assertNotIn("abc.def.ghi", clean)
        self.assertNotIn("ZZZ", clean)
        self.assertIn("[REDACTED]", clean)

    def test_record_audit_does_not_store_secrets(self):
        log = record_audit(
            action=AuditLog.Action.UPDATE,
            entity="accounts.User",
            entity_id=1,
            summary='{"password": "P@ss", "card_number": "4111"}',
        )

        self.assertNotIn("P@ss", log.summary)
        self.assertNotIn("4111", log.summary)