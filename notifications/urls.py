from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.notification_list, name="list"),
    path(
        "<int:notification_id>/read/",
        views.notification_mark_read,
        name="mark_read",
    ),
    path(
        "telegram/",
        views.telegram_delivery_log_list,
        name="telegram_logs",
    ),
    path(
        "webhook/<str:path_token>/",
        views.telegram_webhook,
        name="webhook",
    ),
]