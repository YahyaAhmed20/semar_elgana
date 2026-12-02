import json
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# Telegram error codes that must not be retried automatically.
PERMANENT_ERROR_CODES = {400, 401, 403}


def build_new_order_message(order):
    """
    Build a clear Arabic message for a newly created order.
    Only fields already stored on the order are used. The delivery zone is
    intentionally excluded; the customer sees the address only.
    """

    lines = [
        "طلب جديد",
        f"رقم الطلب: {order.order_number}",
        f"اسم المستلم: {order.recipient_name}",
        f"الهاتف: {order.phone}",
        f"العنوان: {order.address_details}",
    ]

    if order.landmark:
        lines.append(f"علامة مميزة: {order.landmark}")

    lines.append("العناصر:")
    for item in order.items.all():
        lines.append(
            f"- {item.product_name} ({item.option_name}) "
            f"× {item.quantity} {item.unit}"
        )

    lines.append(f"الإجمالي: {order.grand_total} جنيه")
    lines.append(f"طريقة الدفع: {order.get_payment_method_display()}")

    if order.customer_notes:
        lines.append(f"ملاحظات العميل: {order.customer_notes}")

    return "\n".join(lines)


def build_accept_reject_keyboard(order_id):
    return {
        "inline_keyboard": [
            [
                {"text": "✅ قبول الطلب", "callback_data": f"order:{order_id}:accept"},
                {"text": "❌ رفض الطلب", "callback_data": f"order:{order_id}:reject"},
            ]
        ]
    }


def build_delivered_keyboard(order_id):
    """Inline keyboard shown after an order is accepted (out for delivery)."""

    return {
        "inline_keyboard": [
            [
                {
                    "text": "✅ تم تسليم الطلب للعميل",
                    "callback_data": f"order:{order_id}:deliver",
                },
            ]
        ]
    }


def _result(*, ok, error="", retryable=False):
    return {"ok": ok, "error": error, "retryable": retryable}


def send_telegram_message(*, token, chat_id, text, timeout, reply_markup=None):
    """
    Send a message through the Telegram Bot HTTP API.

    Returns a dict: {ok, error, retryable}. Never logs or returns the token.
    HTTP 200 alone is not treated as success; the JSON body must have ok=true.
    """

    if not token:
        return _result(
            ok=False,
            error="Telegram bot token is not configured.",
            retryable=False,
        )

    url = f"{settings.TELEGRAM_API_BASE_URL}/bot{token}/sendMessage"

    data = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup)

    try:
        response = requests.post(
            url,
            data=data,
            timeout=timeout,
        )

    except requests.Timeout:
        return _result(
            ok=False,
            error="Telegram request timed out.",
            retryable=True,
        )

    except requests.ConnectionError:
        return _result(
            ok=False,
            error="Telegram connection error.",
            retryable=True,
        )

    except requests.RequestException:
        return _result(
            ok=False,
            error="Telegram request failed.",
            retryable=True,
        )

    if response.status_code != 200:
        return _result(
            ok=False,
            error=f"Telegram HTTP {response.status_code}.",
            retryable=response.status_code not in PERMANENT_ERROR_CODES,
        )

    try:
        data = response.json()
    except ValueError:
        return _result(
            ok=False,
            error="Invalid Telegram response.",
            retryable=True,
        )

    if not data.get("ok"):
        error_code = data.get("error_code")
        description = data.get("description", "")

        return _result(
            ok=False,
            error=(
                f"Telegram error {error_code}: {description}"
            )[:500],
            retryable=error_code not in PERMANENT_ERROR_CODES,
        )

    return _result(ok=True)


def get_updates(*, token, offset=None, timeout=0, limit=100):
    """
    Fetch pending updates via getUpdates (long-poll optional).

    Returns {ok, result, error, retryable}. Never logs or returns the token.
    """

    if not token:
        return {
            "ok": False,
            "result": [],
            "error": "Telegram bot token is not configured.",
            "retryable": False,
        }

    url = f"{settings.TELEGRAM_API_BASE_URL}/bot{token}/getUpdates"

    data = {"timeout": timeout, "limit": limit}
    if offset is not None:
        data["offset"] = offset

    try:
        response = requests.post(url, data=data, timeout=timeout + 10)

    except requests.RequestException:
        return {
            "ok": False,
            "result": [],
            "error": "Telegram getUpdates request failed.",
            "retryable": True,
        }

    if response.status_code != 200:
        return {
            "ok": False,
            "result": [],
            "error": f"Telegram HTTP {response.status_code}.",
            "retryable": response.status_code not in PERMANENT_ERROR_CODES,
        }

    try:
        body = response.json()
    except ValueError:
        return {
            "ok": False,
            "result": [],
            "error": "Invalid Telegram response.",
            "retryable": True,
        }

    if not body.get("ok"):
        return {
            "ok": False,
            "result": [],
            "error": (
                f"Telegram error {body.get('error_code')}: "
                f"{body.get('description', '')}"
            )[:500],
            "retryable": body.get("error_code") not in PERMANENT_ERROR_CODES,
        }

    return {"ok": True, "result": body.get("result", []), "error": "", "retryable": True}


def answer_callback_query(*, token, callback_query_id, text=""):
    """Answer a callback query so the button stops loading on the client."""

    if not token:
        return _result(ok=False, error="Telegram bot token is not configured.", retryable=False)

    url = f"{settings.TELEGRAM_API_BASE_URL}/bot{token}/answerCallbackQuery"

    try:
        response = requests.post(
            url,
            data={"callback_query_id": callback_query_id, "text": text},
            timeout=10,
        )

    except requests.RequestException:
        return _result(ok=False, error="Telegram answerCallbackQuery failed.", retryable=True)

    if response.status_code != 200:
        return _result(
            ok=False,
            error=f"Telegram HTTP {response.status_code}.",
            retryable=response.status_code not in PERMANENT_ERROR_CODES,
        )

    try:
        body = response.json()
    except ValueError:
        return _result(ok=False, error="Invalid Telegram response.", retryable=True)

    if not body.get("ok"):
        return _result(
            ok=False,
            error=(
                f"Telegram error {body.get('error_code')}: "
                f"{body.get('description', '')}"
            )[:500],
            retryable=body.get("error_code") not in PERMANENT_ERROR_CODES,
        )

    return _result(ok=True)


def edit_message_text(*, token, chat_id, message_id, text):
    """Edit the text of a previously sent message."""

    if not token:
        return _result(ok=False, error="Telegram bot token is not configured.", retryable=False)

    url = f"{settings.TELEGRAM_API_BASE_URL}/bot{token}/editMessageText"

    try:
        response = requests.post(
            url,
            data={"chat_id": chat_id, "message_id": message_id, "text": text},
            timeout=10,
        )

    except requests.RequestException:
        return _result(ok=False, error="Telegram editMessageText failed.", retryable=True)

    if response.status_code != 200:
        return _result(
            ok=False,
            error=f"Telegram HTTP {response.status_code}.",
            retryable=response.status_code not in PERMANENT_ERROR_CODES,
        )

    try:
        body = response.json()
    except ValueError:
        return _result(ok=False, error="Invalid Telegram response.", retryable=True)

    if not body.get("ok"):
        return _result(
            ok=False,
            error=(
                f"Telegram error {body.get('error_code')}: "
                f"{body.get('description', '')}"
            )[:500],
            retryable=body.get("error_code") not in PERMANENT_ERROR_CODES,
        )

    return _result(ok=True)


def edit_message_reply_markup(*, token, chat_id, message_id, reply_markup=None):
    """
    Replace (or remove, when reply_markup is an empty keyboard) the inline
    keyboard of a previously sent message.
    """

    if not token:
        return _result(ok=False, error="Telegram bot token is not configured.", retryable=False)

    url = f"{settings.TELEGRAM_API_BASE_URL}/bot{token}/editMessageReplyMarkup"

    payload = {"chat_id": chat_id, "message_id": message_id}

    if reply_markup is not None:
        payload["reply_markup"] = json.dumps(reply_markup)

    try:
        response = requests.post(url, data=payload, timeout=10)

    except requests.RequestException:
        return _result(ok=False, error="Telegram editMessageReplyMarkup failed.", retryable=True)

    if response.status_code != 200:
        return _result(
            ok=False,
            error=f"Telegram HTTP {response.status_code}.",
            retryable=response.status_code not in PERMANENT_ERROR_CODES,
        )

    try:
        body = response.json()
    except ValueError:
        return _result(ok=False, error="Invalid Telegram response.", retryable=True)

    if not body.get("ok"):
        return _result(
            ok=False,
            error=(
                f"Telegram error {body.get('error_code')}: "
                f"{body.get('description', '')}"
            )[:500],
            retryable=body.get("error_code") not in PERMANENT_ERROR_CODES,
        )

    return _result(ok=True)