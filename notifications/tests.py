import json
import logging
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomerProfile, UserRole
from cart.models import Cart, CartItem
from catalog.models import Category, Product, ProductVariant
from customers.models import Address
from delivery.models import DeliveryZone
from inventory.models import Inventory
from orders.models import Order, OrderStatusHistory
from orders.services import checkout

from .models import Notification, TelegramDeliveryLog
from .selectors import get_telegram_delivery_logs, get_user_notifications
from .services import (
    create_notification,
    deliver_telegram_log,
    mark_notification_read,
    process_due_telegram_logs,
    queue_new_order_telegram,
)

User = get_user_model()


class _FakeResponse:
    def __init__(self, *, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"ok": True}

    def json(self):
        return self._payload


class NotificationTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="notif-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.other_owner = User.objects.create_user(
            email="notif-other-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.customer = User.objects.create_user(
            email="notif-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Notification Customer",
        )

        self.zone = DeliveryZone.objects.create(
            name="Notification Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )

        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Notification Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Notification Address",
            is_active=True,
        )

        category = Category.objects.create(
            name="Notification Category",
            slug="notification-category",
            is_active=True,
        )

        product = Product.objects.create(
            name="Notification Product",
            slug="notification-product",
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

    def test_create_notification_for_owner(self):
        notification = create_notification(
            recipient=self.owner,
            type=Notification.Type.NEW_ORDER,
            title="طلب جديد",
            body="تم إنشاء الطلب",
            event_key="order:1:new_order",
        )

        self.assertEqual(notification.recipient, self.owner)
        self.assertEqual(notification.type, Notification.Type.NEW_ORDER)
        self.assertEqual(notification.title, "طلب جديد")
        self.assertEqual(notification.body, "تم إنشاء الطلب")
        self.assertFalse(notification.is_read)
        self.assertEqual(
            Notification.objects.filter(recipient=self.owner).count(),
            1,
        )

    def test_create_notification_rejects_non_owner_recipient(self):
        with self.assertRaises(PermissionDenied):
            create_notification(
                recipient=self.customer,
                type=Notification.Type.NEW_ORDER,
                title="طلب جديد",
                body="محاولة غير مصرحة",
                event_key="order:2:new_order",
            )

        self.assertEqual(Notification.objects.count(), 0)

    def test_create_notification_deduplicates_same_event(self):
        first = create_notification(
            recipient=self.owner,
            type=Notification.Type.NEW_ORDER,
            title="طلب جديد",
            body="تم إنشاء الطلب",
            event_key="order:3:new_order",
        )

        second = create_notification(
            recipient=self.owner,
            type=Notification.Type.NEW_ORDER,
            title="طلب جديد",
            body="تم إنشاء الطلب",
            event_key="order:3:new_order",
        )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.owner,
                event_key="order:3:new_order",
            ).count(),
            1,
        )

    def test_checkout_creates_single_notification_for_owner(self):
        checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

        self.assertEqual(
            Notification.objects.filter(recipient=self.owner).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.other_owner
            ).count(),
            1,
        )

        notification = Notification.objects.get(recipient=self.owner)

        self.assertEqual(notification.type, Notification.Type.NEW_ORDER)
        self.assertTrue(notification.event_key.endswith(":new_order"))
        self.assertEqual(
            Order.objects.filter(customer=self.customer).count(),
            1,
        )

    def test_notification_failure_does_not_cancel_order(self):
        with patch(
            "notifications.services.create_notification",
            side_effect=RuntimeError("SIMULATED_NOTIFICATION_FAILURE"),
        ):
            order = checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(
            Order.objects.filter(pk=order.pk).count(),
            1,
        )
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(Notification.objects.count(), 0)

    def test_notifications_are_isolated_per_user(self):
        create_notification(
            recipient=self.owner,
            type=Notification.Type.NEW_ORDER,
            title="طلب جديد",
            body="إشعار المالك الأول",
            event_key="order:10:new_order",
        )

        create_notification(
            recipient=self.other_owner,
            type=Notification.Type.NEW_ORDER,
            title="طلب جديد",
            body="إشعار المالك الثاني",
            event_key="order:11:new_order",
        )

        owner_notifications = list(
            get_user_notifications(user=self.owner)
        )
        other_notifications = list(
            get_user_notifications(user=self.other_owner)
        )

        self.assertEqual(len(owner_notifications), 1)
        self.assertEqual(len(other_notifications), 1)
        self.assertEqual(
            owner_notifications[0].body,
            "إشعار المالك الأول",
        )
        self.assertEqual(
            other_notifications[0].body,
            "إشعار المالك الثاني",
        )
        self.assertNotIn(
            self.other_owner,
            [item.recipient for item in owner_notifications],
        )

    def test_notification_failure_for_first_owner_does_not_block_second(self):
        owners = list(
            User.objects
            .filter(role=UserRole.STORE_OWNER, is_active=True)
            .order_by("email")
        )

        first_owner, second_owner = owners[0], owners[1]

        calls = {"count": 0}

        def side_effect(**kwargs):
            calls["count"] += 1

            if calls["count"] == 1:
                raise RuntimeError("SIMULATED_FIRST_OWNER_FAILURE")

            return Notification.objects.create(
                recipient=kwargs["recipient"],
                type=kwargs["type"],
                title=kwargs["title"],
                body=kwargs["body"],
                is_read=False,
                event_key=kwargs["event_key"],
            )

        with patch(
            "notifications.services.create_notification",
            side_effect=side_effect,
        ):
            order = checkout(
                user=self.customer,
                address_id=self.address.pk,
            )

        self.assertEqual(
            Order.objects.filter(pk=order.pk).count(),
            1,
        )
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(
            Notification.objects.filter(recipient=first_owner).count(),
            0,
        )
        self.assertEqual(
            Notification.objects.filter(recipient=second_owner).count(),
            1,
        )
        self.assertEqual(Notification.objects.count(), 1)


@override_settings(TELEGRAM_BOT_TOKEN="TEST_TOKEN")
class TelegramDeliveryTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="tg-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

        self.customer = User.objects.create_user(
            email="tg-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Telegram Customer",
        )

        self.zone = DeliveryZone.objects.create(
            name="Telegram Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )

        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Telegram Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Telegram Address",
            is_active=True,
        )

        category = Category.objects.create(
            name="Telegram Category",
            slug="telegram-category",
            is_active=True,
        )

        product = Product.objects.create(
            name="Telegram Product",
            slug="telegram-product",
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

    def _checkout(self):
        return checkout(
            user=self.customer,
            address_id=self.address.pk,
        )

    def test_successful_send_marks_log_sent(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=200, payload={"ok": True}),
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.SENT)
        self.assertEqual(log.attempts, 1)
        self.assertIsNotNone(log.sent_at)

    def test_http_failure_marks_failed(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=500),
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)
        self.assertEqual(log.attempts, 1)
        self.assertIn("HTTP 500", log.error_description)

    def test_timeout_marks_failed_and_retryable(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            side_effect=requests.Timeout,
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)
        self.assertEqual(log.attempts, 1)
        self.assertIn("timed out", log.error_description)

    def test_http_ok_but_telegram_not_ok_marks_failed(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(
                status_code=200,
                payload={"ok": False, "error_code": 400, "description": "bad"},
            ),
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)
        self.assertIn("Telegram error 400", log.error_description)
        # Permanent error: real attempts count is preserved (not inflated),
        # and the log is marked non-retryable.
        self.assertEqual(log.attempts, 1)
        self.assertFalse(log.retryable)

    def test_duplicate_event_key_is_not_created_twice(self):
        order = self._checkout()

        first = queue_new_order_telegram(order=order)
        second = queue_new_order_telegram(order=order)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            TelegramDeliveryLog.objects.filter(
                event_key=f"order:{order.pk}:new_order"
            ).count(),
            1,
        )

    def test_sent_log_is_not_resent(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=200, payload={"ok": True}),
        ):
            deliver_telegram_log(log)

        with patch(
            "notifications.telegram.requests.post",
        ) as mocked:
            deliver_telegram_log(log)

        mocked.assert_not_called()
        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.SENT)
        self.assertEqual(log.attempts, 1)

    def test_max_attempts_are_respected(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        log.attempts = 5
        log.status = TelegramDeliveryLog.Status.FAILED
        log.save(update_fields=["attempts", "status"])

        with patch(
            "notifications.telegram.requests.post",
        ) as mocked:
            processed = process_due_telegram_logs(max_attempts=5)

        mocked.assert_not_called()
        self.assertEqual(processed, 0)

    def test_telegram_failure_does_not_cancel_order(self):
        order = self._checkout()

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=500),
        ):
            process_due_telegram_logs(max_attempts=5)

        self.assertEqual(
            Order.objects.filter(pk=order.pk).count(),
            1,
        )
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_checkout_does_not_wait_for_send_before_commit(self):
        with patch(
            "notifications.telegram.send_telegram_message",
        ) as mocked_send:
            order = self._checkout()

        mocked_send.assert_not_called()

        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )
        self.assertEqual(log.status, TelegramDeliveryLog.Status.PENDING)

    def test_telegram_failure_does_not_block_internal_notification(self):
        order = self._checkout()

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=500),
        ):
            process_due_telegram_logs(max_attempts=5)

        self.assertEqual(
            Notification.objects.filter(recipient=self.owner).count(),
            1,
        )

    @override_settings(TELEGRAM_BOT_TOKEN="SECRET_TOKEN_123")
    def test_bot_token_is_not_leaked(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        records = []

        class _Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        handler = _Capture()
        root = logging.getLogger()
        root.addHandler(handler)

        try:
            with patch(
                "notifications.telegram.requests.post",
                side_effect=requests.ConnectionError,
            ) as mocked_post:
                deliver_telegram_log(log)

        finally:
            root.removeHandler(handler)

        log.refresh_from_db()
        logged_output = "\n".join(records)

        # The send path actually executed and the error path was taken.
        mocked_post.assert_called_once()
        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)
        self.assertTrue(log.error_description)
        self.assertEqual(log.attempts, 1)
        self.assertTrue(log.retryable)

        self.assertNotIn("SECRET_TOKEN_123", log.error_description)
        self.assertNotIn("SECRET_TOKEN_123", logged_output)
        self.assertNotIn(
            "SECRET_TOKEN_123",
            str(list(TelegramDeliveryLog.objects.values())),
        )

    def test_permanent_error_is_not_retried(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(
                status_code=200,
                payload={
                    "ok": False,
                    "error_code": 403,
                    "description": "forbidden",
                },
            ),
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)
        self.assertEqual(log.attempts, 1)
        self.assertFalse(log.retryable)

        with patch(
            "notifications.telegram.requests.post",
        ) as mocked:
            processed = process_due_telegram_logs(max_attempts=5)

        mocked.assert_not_called()
        self.assertEqual(processed, 0)

    def test_backoff_prevents_immediate_resend(self):
        order = self._checkout()
        log = TelegramDeliveryLog.objects.get(
            event_key=f"order:{order.pk}:new_order"
        )

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=500),
        ):
            deliver_telegram_log(log)

        log.refresh_from_db()

        self.assertEqual(log.attempts, 1)
        self.assertTrue(log.retryable)
        self.assertEqual(log.status, TelegramDeliveryLog.Status.FAILED)

        with patch(
            "notifications.telegram.requests.post",
        ) as mocked:
            deliver_telegram_log(log)

        mocked.assert_not_called()

        log.refresh_from_db()
        self.assertEqual(log.attempts, 1)

        log.last_attempt_at = timezone.now() - timedelta(seconds=3600)
        log.save(update_fields=["last_attempt_at"])

        with patch(
            "notifications.telegram.requests.post",
            return_value=_FakeResponse(status_code=200, payload={"ok": True}),
        ) as mocked:
            deliver_telegram_log(log)

        mocked.assert_called_once()

        log.refresh_from_db()

        self.assertEqual(log.status, TelegramDeliveryLog.Status.SENT)
        self.assertEqual(log.attempts, 2)


class NotificationsViewsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="notif-view-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.other_owner = User.objects.create_user(
            email="notif-view-other@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="notif-view-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="notif-view-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def _notification(self, recipient, title="طلب جديد"):
        return create_notification(
            recipient=recipient,
            type=Notification.Type.NEW_ORDER,
            title=title,
        )

    def test_list_requires_login(self):
        response = self.client.get(reverse("notifications:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_customer_cannot_list(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("notifications:list"))
        self.assertEqual(response.status_code, 403)

    def test_staff_cannot_list(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("notifications:list"))
        self.assertEqual(response.status_code, 403)

    def test_owner_list_shows_only_own(self):
        self._notification(self.owner, "own")
        self._notification(self.other_owner, "other")

        self.client.force_login(self.owner)
        with patch("notifications.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(reverse("notifications:list"))

        self.assertEqual(response.status_code, 200)
        notifications = list(
            mock_render.call_args.args[2]["notifications"]
        )
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].recipient_id, self.owner.pk)

    def test_owner_cannot_mark_other_users_notification(self):
        other = self._notification(self.other_owner, "other")

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "notifications:mark_read",
                kwargs={"notification_id": other.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        other.refresh_from_db()
        self.assertFalse(other.is_read)

    def test_mark_read_via_post(self):
        notification = self._notification(self.owner)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "notifications:mark_read",
                kwargs={"notification_id": notification.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_get_on_mark_read_not_allowed(self):
        notification = self._notification(self.owner)

        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "notifications:mark_read",
                kwargs={"notification_id": notification.pk},
            )
        )

        self.assertEqual(response.status_code, 405)
        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_mark_read_idempotent(self):
        notification = self._notification(self.owner)
        url = reverse(
            "notifications:mark_read",
            kwargs={"notification_id": notification.pk},
        )

        self.client.force_login(self.owner)
        first = self.client.post(url)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

        second = self.client.post(url)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_telegram_log_list_requires_login(self):
        response = self.client.get(
            reverse("notifications:telegram_logs")
        )
        self.assertEqual(response.status_code, 302)

    def test_customer_cannot_view_telegram_logs(self):
        self.client.force_login(self.customer)
        response = self.client.get(
            reverse("notifications:telegram_logs")
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_can_view_telegram_logs_without_secrets(self):
        log = TelegramDeliveryLog.objects.create(
            event_key="order:1:new_order",
            event_type=TelegramDeliveryLog.EventType.NEW_ORDER,
            chat_id="123",
        )

        self.client.force_login(self.owner)
        with patch("notifications.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(
                reverse("notifications:telegram_logs")
            )

        self.assertEqual(response.status_code, 200)
        rows = list(mock_render.call_args.args[2]["logs"])
        self.assertEqual(len(rows), 1)

        row = rows[0]
        self.assertNotIn("chat_id", row)
        self.assertNotIn("event_key", row)
        self.assertNotIn("bot_token", row)
        self.assertNotIn("token", row)

        for field in (
            "event_type",
            "status",
            "attempts",
            "retryable",
            "last_attempt_at",
            "sent_at",
            "error_description",
            "created_at",
            "updated_at",
        ):
            self.assertIn(field, row)

    def test_selector_caps_at_50(self):
        TelegramDeliveryLog.objects.bulk_create([
            TelegramDeliveryLog(
                event_key=f"order:{index}:new_order",
                event_type=TelegramDeliveryLog.EventType.NEW_ORDER,
                chat_id="1",
            )
            for index in range(60)
        ])

        self.assertEqual(
            len(get_telegram_delivery_logs(limit=100)),
            50,
        )
        self.assertEqual(
            len(get_telegram_delivery_logs()),
            50,
        )

    def test_view_calls_service_with_actor(self):
        notification = self._notification(self.owner)

        self.client.force_login(self.owner)
        with patch(
            "notifications.views.mark_notification_read"
        ) as mock_mark:
            response = self.client.post(
                reverse(
                    "notifications:mark_read",
                    kwargs={"notification_id": notification.pk},
                )
            )

        self.assertEqual(response.status_code, 302)
        mock_mark.assert_called_once()
        _, kwargs = mock_mark.call_args
        self.assertEqual(kwargs["notification_id"], notification.pk)
        self.assertEqual(kwargs["actor"], self.owner)


@override_settings(
    TELEGRAM_BOT_TOKEN="TEST_TOKEN",
    TELEGRAM_CHAT_ID="555",
)
class TelegramCallbackFlowTests(TestCase):
    """Full order lifecycle driven from Telegram: accept -> delivered."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="flow-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="flow-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Flow Customer",
        )
        self.zone = DeliveryZone.objects.create(
            name="Flow Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )
        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Flow Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Flow Address",
            is_active=True,
        )
        category = Category.objects.create(
            name="Flow Category",
            slug="flow-category",
            is_active=True,
        )
        product = Product.objects.create(
            name="Flow Product",
            slug="flow-product",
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
        CartItem.objects.create(cart=cart, variant=variant, quantity=1)

    def _order(self):
        return checkout(user=self.customer, address_id=self.address.pk)

    def _callback(self, order, action, *, from_id="555"):
        return {
            "id": f"cb-{order.pk}-{action}",
            "data": f"order:{order.pk}:{action}",
            "from": {"id": from_id},
            "message": {"chat": {"id": 555}, "message_id": 99},
        }

    def _press(self, order, action, *, from_id="555"):
        from .services import handle_telegram_callback

        with patch(
            "notifications.services.telegram.answer_callback_query",
            return_value={"ok": True},
        ) as m_answer, patch(
            "notifications.services.telegram.edit_message_text",
            return_value={"ok": True},
        ) as m_text, patch(
            "notifications.services.telegram.edit_message_reply_markup",
            return_value={"ok": True},
        ) as m_markup:
            handle_telegram_callback(
                callback_query=self._callback(order, action, from_id=from_id)
            )

        return {
            "answer": m_answer,
            "text": m_text,
            "markup": m_markup,
        }

    def test_accept_moves_to_out_for_delivery_and_shows_deliver_button(self):
        order = self._order()
        calls = self._press(order, "accept")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)
        self.assertTrue(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.OUT_FOR_DELIVERY
            ).exists()
        )
        # The delivered button must be attached to the edited message.
        _, kwargs = calls["markup"].call_args
        self.assertEqual(
            kwargs["reply_markup"], telegram_build_delivered(order.pk)
        )
        calls["answer"].assert_called_once()

    def test_deliver_moves_to_delivered_and_records_history(self):
        order = self._order()
        self._press(order, "accept")
        calls = self._press(order, "deliver")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        history = OrderStatusHistory.objects.filter(
            order=order, new_status=Order.Status.DELIVERED
        )
        self.assertEqual(history.count(), 1)
        self.assertIsNotNone(history.first().created_at)
        _, kwargs = calls["text"].call_args
        self.assertIn("تم تسليم", kwargs["text"])
        # Keyboard cleared after delivery.
        _, markup_kwargs = calls["markup"].call_args
        self.assertEqual(markup_kwargs["reply_markup"], {"inline_keyboard": []})

    def test_delivered_order_appears_in_sales_report(self):
        from reports.services import sales_report

        order = self._order()
        self._press(order, "accept")
        self._press(order, "deliver")

        today = timezone.localdate()
        report = sales_report(
            start=today - timedelta(days=1),
            end=today + timedelta(days=1),
        )
        self.assertEqual(report["delivered_orders"], 1)
        self.assertEqual(report["gross_sales"], order.grand_total - order.delivery_fee)

    def test_cannot_deliver_pending_order(self):
        order = self._order()
        calls = self._press(order, "deliver")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertFalse(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.DELIVERED
            ).exists()
        )
        _, kwargs = calls["answer"].call_args
        self.assertIn("تعذّر", kwargs["text"])

    def test_cannot_deliver_rejected_order(self):
        order = self._order()
        self._press(order, "reject")
        calls = self._press(order, "deliver")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REJECTED)
        self.assertFalse(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.DELIVERED
            ).exists()
        )
        _, kwargs = calls["answer"].call_args
        self.assertIn("تعذّر", kwargs["text"])

    def test_double_deliver_is_blocked(self):
        order = self._order()
        self._press(order, "accept")
        self._press(order, "deliver")
        calls = self._press(order, "deliver")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.DELIVERED
            ).count(),
            1,
        )
        _, kwargs = calls["answer"].call_args
        self.assertIn("تعذّر", kwargs["text"])

    def test_reject_button_unaffected(self):
        order = self._order()
        calls = self._press(order, "reject")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REJECTED)
        _, kwargs = calls["text"].call_args
        self.assertIn("رفض", kwargs["text"])
        _, markup_kwargs = calls["markup"].call_args
        self.assertEqual(markup_kwargs["reply_markup"], {"inline_keyboard": []})
        _, answer_kwargs = calls["answer"].call_args
        self.assertIn("رفض", answer_kwargs["text"])

    def test_unauthorized_user_cannot_drive_flow(self):
        order = self._order()
        calls = self._press(order, "accept", from_id="999")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)
        _, kwargs = calls["answer"].call_args
        self.assertIn("غير مخول", kwargs["text"])


def telegram_build_delivered(order_id):
    from .telegram import build_delivered_keyboard

    return build_delivered_keyboard(order_id)


@override_settings(
    TELEGRAM_BOT_TOKEN="TEST_TOKEN",
    TELEGRAM_CHAT_ID="555",
    TELEGRAM_WEBHOOK_SECRET_TOKEN="webhook-secret",
    TELEGRAM_WEBHOOK_PATH_TOKEN="webhook-path",
)
class TelegramWebhookViewTests(TestCase):
    """Webhook endpoint reusing handle_telegram_callback (no parallel logic)."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="hook-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="hook-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Hook Customer",
        )
        self.zone = DeliveryZone.objects.create(
            name="Hook Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )
        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Hook Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Hook Address",
            is_active=True,
        )
        category = Category.objects.create(
            name="Hook Category",
            slug="hook-category",
            is_active=True,
        )
        product = Product.objects.create(
            name="Hook Product",
            slug="hook-product",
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
        CartItem.objects.create(cart=cart, variant=variant, quantity=1)

    def _order(self):
        return checkout(user=self.customer, address_id=self.address.pk)

    def _url(self, path_token="webhook-path"):
        return reverse(
            "notifications:webhook",
            kwargs={"path_token": path_token},
        )

    def _callback(self, order, action, *, from_id="555", chat_id=555):
        return {
            "id": f"hook-{order.pk}-{action}",
            "data": f"order:{order.pk}:{action}",
            "from": {"id": from_id},
            "message": {"chat": {"id": chat_id}, "message_id": 99},
        }

    def _post(self, payload, *, path_token="webhook-path", secret="webhook-secret"):
        return self.client.post(
            self._url(path_token),
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret,
        )

    def _press(self, order, action, **kwargs):
        with patch(
            "notifications.services.telegram.answer_callback_query",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_text",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_reply_markup",
            return_value={"ok": True},
        ):
            return self._post({"callback_query": self._callback(order, action, **kwargs)})

    def test_valid_callback_accepted(self):
        order = self._order()
        response = self._press(order, "accept")

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)

    def test_invalid_secret_token_rejected(self):
        order = self._order()
        response = self._post(
            {"callback_query": self._callback(order, "accept")},
            secret="wrong-secret",
        )

        self.assertEqual(response.status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_invalid_path_token_rejected(self):
        order = self._order()
        response = self._post(
            {"callback_query": self._callback(order, "accept")},
            path_token="wrong-path",
        )

        self.assertEqual(response.status_code, 404)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_get_not_allowed(self):
        response = self.client.get(self._url())

        self.assertEqual(response.status_code, 405)

    def test_invalid_json_rejected(self):
        response = self.client.post(
            self._url(),
            data="not-json",
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="webhook-secret",
        )

        self.assertEqual(response.status_code, 400)

    def test_update_without_callback_is_ignored(self):
        order = self._order()
        response = self._post({"update_id": 1})

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_unauthorized_user_rejected(self):
        order = self._order()
        response = self._press(order, "accept", from_id="999")

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_unauthorized_chat_rejected(self):
        order = self._order()
        response = self._press(order, "accept", chat_id=999)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_duplicate_callback_not_executed_twice(self):
        order = self._order()
        self._press(order, "accept")
        self._press(order, "accept")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.OUT_FOR_DELIVERY
            ).count(),
            1,
        )

    def test_status_change_goes_through_existing_service(self):
        order = self._order()

        with patch(
            "orders.services.transition_order_status"
        ) as mock_transition, patch(
            "notifications.services.telegram.answer_callback_query",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_text",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_reply_markup",
            return_value={"ok": True},
        ):
            response = self._post(
                {"callback_query": self._callback(order, "accept")}
            )

        self.assertEqual(response.status_code, 200)
        mock_transition.assert_called_once()
        _, kwargs = mock_transition.call_args
        self.assertEqual(kwargs["order_id"], order.pk)
        self.assertEqual(kwargs["new_status"], Order.Status.OUT_FOR_DELIVERY)

    def test_fallback_uses_chat_id_when_owner_id_unset(self):
        # No TELEGRAM_OWNER_USER_ID in this class -> owner id falls back to chat id.
        order = self._order()
        response = self._press(order, "accept", from_id="555", chat_id=555)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)


@override_settings(
    TELEGRAM_BOT_TOKEN="TEST_TOKEN",
    TELEGRAM_CHAT_ID="555",
    TELEGRAM_OWNER_USER_ID="777",
    TELEGRAM_WEBHOOK_SECRET_TOKEN="webhook-secret",
    TELEGRAM_WEBHOOK_PATH_TOKEN="webhook-path",
)
class TelegramWebhookOwnerIdentityTests(TestCase):
    """Owner user id (from.id) separated from authorized chat id."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="ident-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="ident-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        CustomerProfile.objects.create(
            user=self.customer,
            display_name="Ident Customer",
        )
        self.zone = DeliveryZone.objects.create(
            name="Ident Zone",
            delivery_fee="20.00",
            minimum_order="0.00",
            estimated_delivery_minutes=30,
        )
        self.address = Address.objects.create(
            user=self.customer,
            recipient_name="Ident Recipient",
            phone="01000000000",
            delivery_zone=self.zone,
            address_details="Ident Address",
            is_active=True,
        )
        category = Category.objects.create(
            name="Ident Category",
            slug="ident-category",
            is_active=True,
        )
        product = Product.objects.create(
            name="Ident Product",
            slug="ident-product",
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
        CartItem.objects.create(cart=cart, variant=variant, quantity=1)

    def _order(self):
        return checkout(user=self.customer, address_id=self.address.pk)

    def _url(self, path_token="webhook-path"):
        return reverse(
            "notifications:webhook",
            kwargs={"path_token": path_token},
        )

    def _callback(self, order, action, *, from_id="777", chat_id=555):
        return {
            "id": f"ident-{order.pk}-{action}",
            "data": f"order:{order.pk}:{action}",
            "from": {"id": from_id},
            "message": {"chat": {"id": chat_id}, "message_id": 99},
        }

    def _post(self, payload):
        return self.client.post(
            self._url(),
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="webhook-secret",
        )

    def _press(self, order, action, **kwargs):
        with patch(
            "notifications.services.telegram.answer_callback_query",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_text",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_reply_markup",
            return_value={"ok": True},
        ):
            return self._post({"callback_query": self._callback(order, action, **kwargs)})

    def test_valid_owner_and_chat_processed(self):
        order = self._order()
        response = self._press(order, "accept")

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)

    def test_wrong_owner_with_valid_chat_rejected(self):
        order = self._order()
        response = self._press(order, "accept", from_id="999")

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_valid_owner_with_wrong_chat_rejected(self):
        order = self._order()
        response = self._press(order, "accept", chat_id=999)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_transient_error_returns_5xx(self):
        order = self._order()
        with patch(
            "notifications.views.handle_telegram_callback",
            side_effect=RuntimeError("TRANSIENT_DB_ERROR"),
        ):
            response = self._post(
                {"callback_query": self._callback(order, "accept")}
            )

        self.assertEqual(response.status_code, 500)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_resend_after_success_does_not_repeat(self):
        order = self._order()
        self._press(order, "accept")
        self._press(order, "accept")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.OUT_FOR_DELIVERY
            ).count(),
            1,
        )

    def test_edit_failure_after_transition_keeps_status(self):
        order = self._order()
        with patch(
            "notifications.services.telegram.answer_callback_query",
            return_value={"ok": True},
        ), patch(
            "notifications.services.telegram.edit_message_text",
            side_effect=RuntimeError("EDIT_FAILED"),
        ), patch(
            "notifications.services.telegram.edit_message_reply_markup",
            return_value={"ok": True},
        ):
            response = self._post(
                {"callback_query": self._callback(order, "accept")}
            )

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.OUT_FOR_DELIVERY)
        self.assertEqual(
            OrderStatusHistory.objects.filter(
                order=order, new_status=Order.Status.OUT_FOR_DELIVERY
            ).count(),
            1,
        )


class ProcessTelegramRetriesCommandTests(TestCase):
    """Tests for the retry worker command (single run and --loop)."""

    _MODULE = "notifications.management.commands.process_telegram_retries"

    def test_single_run_unchanged(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            return_value=3,
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ) as mock_sleep:
            call_command("process_telegram_retries")

        mock_process.assert_called_once_with(limit=50, max_attempts=5)
        mock_sleep.assert_not_called()

    def test_loop_runs_multiple_cycles(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            side_effect=[1, 2, KeyboardInterrupt],
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ) as mock_sleep:
            call_command("process_telegram_retries", loop=True, sleep=0.5)

        self.assertEqual(mock_process.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_loop_respects_sleep_interval(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            side_effect=[0, KeyboardInterrupt],
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ) as mock_sleep:
            call_command("process_telegram_retries", loop=True, sleep=0.5)

        self.assertEqual(mock_process.call_count, 2)
        mock_sleep.assert_called_once_with(0.5)

    def test_exception_in_cycle_does_not_stop_worker(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            side_effect=[RuntimeError("CYCLE_FAIL"), 0, KeyboardInterrupt],
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ) as mock_sleep:
            call_command("process_telegram_retries", loop=True, sleep=0.5)

        # The failing cycle is followed by a normal cycle, then clean stop.
        self.assertEqual(mock_process.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_keyboard_interrupt_stops_cleanly(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            side_effect=KeyboardInterrupt,
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ):
            call_command("process_telegram_retries", loop=True, sleep=0.5)

        mock_process.assert_called_once()

    def test_loop_respects_limit_and_max_attempts(self):
        with patch(
            f"{self._MODULE}.process_due_telegram_logs",
            side_effect=[0, KeyboardInterrupt],
        ) as mock_process, patch(
            f"{self._MODULE}.time.sleep"
        ):
            call_command(
                "process_telegram_retries",
                loop=True,
                sleep=0.5,
                limit=7,
                max_attempts=9,
            )

        for call in mock_process.call_args_list:
            self.assertEqual(call.kwargs["limit"], 7)
            self.assertEqual(call.kwargs["max_attempts"], 9)
