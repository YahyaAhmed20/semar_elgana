import json
import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.permissions import is_store_owner

from .selectors import (
    get_telegram_delivery_logs,
    get_user_notifications,
)
from .services import handle_telegram_callback, mark_notification_read

logger = logging.getLogger(__name__)


def _require_store_owner(user):
    if not is_store_owner(user):
        raise PermissionDenied(
            "الإشعارات متاحة لمالك المتجر فقط."
        )


def _show_errors(request, error):
    if isinstance(error, PermissionDenied):
        messages.error(request, str(error))
        return

    if hasattr(error, "message_dict"):
        for field_errors in error.message_dict.values():
            for message in field_errors:
                messages.error(request, message)
        return

    for message in error.messages:
        messages.error(request, message)


@login_required
def notification_list(request):
    _require_store_owner(request.user)

    notifications = get_user_notifications(user=request.user)

    return render(
        request,
        "notifications/notification_list.html",
        {"notifications": notifications},
    )


@login_required
@require_POST
def notification_mark_read(request, notification_id):
    _require_store_owner(request.user)

    try:
        mark_notification_read(
            notification_id=notification_id,
            actor=request.user,
        )

    except (ValidationError, PermissionDenied) as error:
        _show_errors(request, error)
        return redirect("notifications:list")

    return redirect("notifications:list")


@login_required
def telegram_delivery_log_list(request):
    _require_store_owner(request.user)

    logs = get_telegram_delivery_logs(limit=50)

    return render(
        request,
        "notifications/telegram_delivery_log_list.html",
        {"logs": logs},
    )


def _webhook_configured():
    return bool(
        getattr(settings, "TELEGRAM_BOT_TOKEN", "")
        and getattr(settings, "TELEGRAM_WEBHOOK_SECRET_TOKEN", "")
        and getattr(settings, "TELEGRAM_WEBHOOK_PATH_TOKEN", "")
    )


def _webhook_ack():
    """Acknowledge to Telegram so it does not re-deliver the update."""

    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def telegram_webhook(request, path_token):
    """
    Receive Telegram callback_query updates over Webhook.

    Reuses the existing ``handle_telegram_callback`` service so order state
    transitions stay governed by ``transition_order_status`` (no parallel
    order logic). Only the store owner configured via ``TELEGRAM_CHAT_ID`` may
    act; both ``from.id`` and ``message.chat.id`` are verified separately.
    """

    if not _webhook_configured():
        return JsonResponse({"ok": False}, status=404)

    expected_path = str(settings.TELEGRAM_WEBHOOK_PATH_TOKEN)
    if not secrets.compare_digest(str(path_token), expected_path):
        return JsonResponse({"ok": False}, status=404)

    provided_secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token", ""
    )
    expected_secret = str(settings.TELEGRAM_WEBHOOK_SECRET_TOKEN)
    if not secrets.compare_digest(str(provided_secret), expected_secret):
        return JsonResponse({"ok": False}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"ok": False}, status=400)

    callback_query = payload.get("callback_query")

    # Ignore unsupported update types safely (ack so Telegram stops resending).
    if not isinstance(callback_query, dict):
        return _webhook_ack()

    from_id = (callback_query.get("from") or {}).get("id")
    message = callback_query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")

    owner_user_id = str(
        getattr(settings, "TELEGRAM_OWNER_USER_ID", "")
        or getattr(settings, "TELEGRAM_CHAT_ID", "")
    ).strip()
    authorized_chat_id = str(
        getattr(settings, "TELEGRAM_CHAT_ID", "")
    ).strip()

    if (
        not owner_user_id
        or not authorized_chat_id
        or str(from_id) != owner_user_id
        or str(chat_id) != authorized_chat_id
    ):
        return _webhook_ack()

    try:
        handle_telegram_callback(callback_query=callback_query)
    except Exception:
        # Unexpected/transient failure: ask Telegram to re-deliver. Replays are
        # safe because transition_order_status is atomic and the state machine
        # rejects duplicate transitions.
        logger.exception("Telegram webhook callback handling failed")
        return JsonResponse({"ok": False}, status=500)

    return _webhook_ack()