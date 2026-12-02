import logging
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.permissions import is_store_owner

from . import telegram
from .models import Notification, TelegramDeliveryLog

logger = logging.getLogger(__name__)


def _validate_text(value, field_name, *, max_length=None):
    if not isinstance(value, str):
        raise ValidationError({field_name: "القيمة يجب أن تكون نصًا."})

    value = value.strip()

    if not value:
        raise ValidationError({field_name: "هذا الحقل مطلوب."})

    if max_length is not None and len(value) > max_length:
        raise ValidationError({
            field_name: f"الحد الأقصى {max_length} حرفًا."
        })

    return value


@transaction.atomic
def create_notification(
    *,
    recipient,
    type,
    title,
    body="",
    event_key="",
):
    """
    Create an internal notification for a store owner.

    Only active store owners may receive notifications. When an event_key
    is provided, the operation is idempotent per recipient so an unintended
    re-execution does not create a duplicate notification.
    """

    if not is_store_owner(recipient):
        raise PermissionDenied(
            "الإشعارات الداخلية متاحة لمالك المتجر فقط."
        )

    if type not in Notification.Type.values:
        raise ValidationError("نوع الإشعار غير صحيح.")

    title = _validate_text(title, "title", max_length=150)

    if not isinstance(body, str):
        raise ValidationError({"body": "النص يجب أن يكون نصًا."})

    body = body.strip()

    if not isinstance(event_key, str):
        raise ValidationError({"event_key": "مفتاح الحدث غير صحيح."})

    event_key = event_key.strip()

    if len(event_key) > 100:
        raise ValidationError({
            "event_key": "مفتاح الحدث لا يمكن أن يتجاوز 100 حرف."
        })

    if event_key:
        notification, _ = Notification.objects.get_or_create(
            recipient=recipient,
            event_key=event_key,
            defaults={
                "type": type,
                "title": title,
                "body": body,
                "is_read": False,
            },
        )

        return notification

    return Notification.objects.create(
        recipient=recipient,
        type=type,
        title=title,
        body=body,
        is_read=False,
        event_key="",
    )


@transaction.atomic
def mark_notification_read(*, notification_id, actor):
    """
    Mark a single notification as read for its owner.

    Only the store owner who received the notification may mark it read.
    The operation is idempotent and never touches another user's row.
    """

    if not is_store_owner(actor):
        raise PermissionDenied(
            "تعليم الإشعارات كمقروءة متاح لمالك المتجر فقط."
        )

    notification = (
        Notification.objects
        .select_for_update()
        .filter(pk=notification_id, recipient=actor)
        .first()
    )

    if notification is None:
        raise ValidationError("الإشعار غير موجود.")

    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=["is_read"])

    return notification


def _telegram_max_attempts():
    return max(1, int(getattr(settings, "TELEGRAM_MAX_ATTEMPTS", 5)))


def _telegram_retry_delay(attempts):
    """
    Exponential backoff based on the number of attempts already made.
    """

    base = max(1, int(getattr(settings, "TELEGRAM_RETRY_BASE_SECONDS", 60)))
    exponent = max(0, attempts - 1)
    delay = base * (2 ** exponent)

    cap = max(base, 3600)

    return min(delay, cap)


def _parse_order_id(event_key):
    parts = event_key.split(":")

    if len(parts) >= 2 and parts[0] == "order" and parts[1].isdigit():
        return int(parts[1])

    return None


def _build_message_for_log(log):
    from orders.models import Order

    order_id = _parse_order_id(log.event_key)

    if order_id is None:
        raise ValidationError("Unknown Telegram event.")

    order = Order.objects.filter(pk=order_id).first()

    if order is None:
        raise ValidationError("Order no longer exists.")

    return telegram.build_new_order_message(order)


@transaction.atomic
def queue_new_order_telegram(*, order):
    """
    Register a pending Telegram delivery for a new order.

    This only creates a PENDING log row; it never performs a network call,
    so it is safe to call before the checkout transaction commits.
    """

    event_key = f"order:{order.pk}:new_order"

    log, _ = TelegramDeliveryLog.objects.get_or_create(
        event_key=event_key,
        defaults={
            "event_type": TelegramDeliveryLog.EventType.NEW_ORDER,
            "chat_id": str(getattr(settings, "TELEGRAM_CHAT_ID", "")),
            "status": TelegramDeliveryLog.Status.PENDING,
        },
    )

    return log


@transaction.atomic
def deliver_telegram_log(log):
    """
    Perform a single delivery attempt for the given log row.

    The row is locked with select_for_update so two workers cannot process
    the same log concurrently. Already SENT logs are never re-sent.
    """

    log = (
        TelegramDeliveryLog.objects
        .select_for_update()
        .get(pk=log.pk)
    )

    if log.status == TelegramDeliveryLog.Status.SENT:
        return log

    if not log.retryable:
        return log

    max_attempts = _telegram_max_attempts()

    if log.attempts >= max_attempts:
        return log

    now = timezone.now()

    if log.attempts > 0 and log.last_attempt_at is not None:
        delay = timedelta(seconds=_telegram_retry_delay(log.attempts))

        if now - log.last_attempt_at < delay:
            return log

    log.attempts += 1
    log.last_attempt_at = now

    reply_markup = None
    order_id = _parse_order_id(log.event_key)
    if log.event_type == TelegramDeliveryLog.EventType.NEW_ORDER and order_id is not None:
        reply_markup = telegram.build_accept_reject_keyboard(order_id)

    try:
        text = _build_message_for_log(log)

        result = telegram.send_telegram_message(
            token=getattr(settings, "TELEGRAM_BOT_TOKEN", ""),
            chat_id=log.chat_id,
            text=text,
            timeout=int(getattr(settings, "TELEGRAM_TIMEOUT_SECONDS", 10)),
            reply_markup=reply_markup,
        )

    except Exception:
        log.status = TelegramDeliveryLog.Status.FAILED
        log.retryable = False
        log.error_description = "Telegram delivery raised an error."
        log.save(
            update_fields=[
                "attempts",
                "last_attempt_at",
                "status",
                "retryable",
                "error_description",
                "updated_at",
            ]
        )

        return log

    if result["ok"]:
        log.status = TelegramDeliveryLog.Status.SENT
        log.retryable = True
        log.sent_at = now
        log.error_description = ""
    else:
        log.status = TelegramDeliveryLog.Status.FAILED
        log.retryable = bool(result["retryable"])
        log.error_description = result["error"][:500]

    log.save(
        update_fields=[
            "attempts",
            "last_attempt_at",
            "status",
            "retryable",
            "sent_at",
            "error_description",
            "updated_at",
        ]
    )

    return log


def process_due_telegram_logs(*, limit=50, max_attempts=None):
    """
    Process logs that are due for a retry.

    A log is due when it is not SENT, has not exceeded the attempt limit,
    and its backoff window has elapsed. Returns the number processed.
    """

    if max_attempts is None:
        max_attempts = _telegram_max_attempts()

    now = timezone.now()

    candidates = list(
        TelegramDeliveryLog.objects
        .filter(
            status__in=[
                TelegramDeliveryLog.Status.PENDING,
                TelegramDeliveryLog.Status.FAILED,
            ],
            attempts__lt=max_attempts,
            retryable=True,
        )
        .order_by("created_at", "id")[:limit]
    )

    processed = 0

    for log in candidates:
        if log.attempts > 0 and log.last_attempt_at is not None:
            delay = timedelta(seconds=_telegram_retry_delay(log.attempts))

            if now - log.last_attempt_at < delay:
                continue

        deliver_telegram_log(log)
        processed += 1

    return processed


def _authorized_owner_user(from_user_id):
    """
    Return the store-owner User only when the Telegram user id matches the
    configured owner identity.

    The owner identity is ``TELEGRAM_OWNER_USER_ID`` when set, otherwise it
    falls back to ``TELEGRAM_CHAT_ID`` (backward compatible). Only the store
    owner role is ever resolved; staff or any other account is never granted
    access.
    """

    owner_user_id = str(
        getattr(settings, "TELEGRAM_OWNER_USER_ID", "")
        or getattr(settings, "TELEGRAM_CHAT_ID", "")
    ).strip()

    if not owner_user_id or str(from_user_id) != owner_user_id:
        return None

    from accounts.models import User, UserRole

    return (
        User.objects
        .filter(role=UserRole.STORE_OWNER)
        .order_by("id")
        .first()
    )


def handle_telegram_callback(*, callback_query):
    """
    Process a single callback_query (accept/reject/deliver) for an order.

    Security: only the configured owner chat id may act. The order must be in a
    state that permits the requested transition; transition_order_status
    enforces allowed transitions and row locking, so repeated or conflicting
    presses (including a second "deliver") fail safely without duplicating
    history or re-delivering.
    """

    from orders.services import transition_order_status
    from orders.models import Order

    callback_id = callback_query.get("id", "")
    data = callback_query.get("data", "") or ""
    from_id = (callback_query.get("from") or {}).get("id")

    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")

    def answer(text):
        telegram.answer_callback_query(
            token=token,
            callback_query_id=callback_id,
            text=text,
        )

    parts = data.split(":")

    if (
        len(parts) != 3
        or parts[0] != "order"
        or not parts[1].isdigit()
        or parts[2] not in ("accept", "reject", "deliver")
    ):
        answer("أمر غير صالح.")
        return

    order_id = int(parts[1])
    action = parts[2]

    owner = _authorized_owner_user(from_id)

    if owner is None:
        answer("غير مخول بتنفيذ هذا الإجراء.")
        return

    if action == "accept":
        new_status = Order.Status.OUT_FOR_DELIVERY
    elif action == "deliver":
        new_status = Order.Status.DELIVERED
    else:
        new_status = Order.Status.REJECTED

    reason = {
        "accept": "",
        "deliver": "تم التسليم للعميل عبر Telegram",
        "reject": "مرفوض من المالك عبر Telegram",
    }[action]

    try:
        transition_order_status(
            order_id=order_id,
            new_status=new_status,
            performed_by=owner,
            reason=reason,
        )

    except PermissionDenied:
        answer("غير مخول بتنفيذ هذا الإجراء.")
        return

    except ValidationError as error:
        answer(f"تعذّر التنفيذ: {error.messages[0]}")
        return

    message = callback_query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")

    final_text = {
        "accept": "✅ تم قبول الطلب — الحالة: جاري التوصيل",
        "deliver": "✅ تم تسليم الطلب للعميل — الحالة: تم التسليم",
        "reject": "❌ تم رفض الطلب",
    }[action]

    # After acceptance, keep a single "delivered" button; otherwise clear it.
    reply_markup = (
        telegram.build_delivered_keyboard(order_id)
        if action == "accept"
        else {"inline_keyboard": []}
    )

    if chat_id is not None and message_id is not None:
        try:
            telegram.edit_message_text(
                token=token,
                chat_id=chat_id,
                message_id=message_id,
                text=final_text,
            )
            telegram.edit_message_reply_markup(
                token=token,
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=reply_markup,
            )
        except Exception:
            logger.exception(
                "Failed to update Telegram message for order %s",
                order_id,
            )

    answer(
        {
            "accept": "تم قبول الطلب ونقله إلى جاري التوصيل.",
            "deliver": "تم تسليم الطلب للعميل.",
            "reject": "تم رفض الطلب.",
        }[action]
    )


def process_telegram_callbacks(*, limit=100, timeout=0):
    """
    Poll getUpdates and process pending callback_query updates.

    Returns a dict: {"processed": int, "connected": bool}. ``connected`` is
    False when getUpdates itself failed (e.g. network error), so callers can
    distinguish a transport failure from a successful poll with no updates.

    The update offset is advanced only after processing, so an interrupted run
    re-fetches unprocessed updates (at-least-once). Duplicate/conflicting
    presses are made effectively idempotent by the order state machine.
    """

    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")

    updates = telegram.get_updates(
        token=token,
        offset=None,
        timeout=timeout,
        limit=limit,
    )

    if not updates["ok"]:
        return {"processed": 0, "connected": False}

    processed = 0
    max_update_id = None

    for update in updates["result"]:
        update_id = update.get("update_id")

        if update_id is not None:
            max_update_id = update_id if max_update_id is None else max(max_update_id, update_id)

        callback_query = update.get("callback_query")

        if callback_query:
            handle_telegram_callback(callback_query=callback_query)
            processed += 1

    if max_update_id is not None:
        confirmation = telegram.get_updates(
            token=token,
            offset=max_update_id + 1,
            timeout=0,
            limit=1,
        )

        if not confirmation["ok"]:
            return {"processed": processed, "connected": False}

    return {"processed": processed, "connected": True}