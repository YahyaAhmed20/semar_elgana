from .models import Notification, TelegramDeliveryLog


def get_user_notifications(*, user, limit=50):
    """
    Return the given user's notifications, newest first.
    Scoped strictly to the provided user to prevent cross-user leakage.
    """

    return (
        Notification.objects
        .filter(recipient=user)
        .select_related("recipient")
        .order_by("-created_at", "-id")[:limit]
    )


def get_telegram_delivery_logs(*, limit=50):
    """
    Return the most recent Telegram delivery logs (owner-facing view).

    Only the fields required by the interface are exposed; chat_id, event_key
    and any other unnecessary data are never passed to the view. The result is
    capped at 50 rows regardless of the requested limit. The model stores no
    bot token or secret. Access must be restricted to the store owner at the
    view layer.
    """

    capped = max(0, min(int(limit), 50))

    return list(
        TelegramDeliveryLog.objects
        .all()
        .order_by("-created_at", "-id")
        .values(
            "event_type",
            "status",
            "attempts",
            "retryable",
            "last_attempt_at",
            "sent_at",
            "error_description",
            "created_at",
            "updated_at",
        )[:capped]
    )