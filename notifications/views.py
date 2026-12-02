from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_store_owner

from .selectors import (
    get_telegram_delivery_logs,
    get_user_notifications,
)
from .services import mark_notification_read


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