from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("", views.order_list, name="list"),
    path(
        "status/",
        views.order_status_json,
        name="status",
    ),
    path(
        "checkout/",
        views.checkout_view,
        name="checkout",
    ),
    path(
        "<int:order_id>/",
        views.order_detail,
        name="detail",
    ),
    path(
        "<int:order_id>/status/",
        views.order_update_status,
        name="update_status",
    ),
    path(
        "<int:order_id>/cancel/",
        views.order_cancel,
        name="cancel",
    ),
]