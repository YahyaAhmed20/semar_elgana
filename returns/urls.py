from django.urls import path

from . import views

app_name = "returns"

urlpatterns = [
    path("", views.return_list, name="list"),
    path("create/", views.return_create, name="create"),
    path(
        "<int:return_request_id>/",
        views.return_detail,
        name="detail",
    ),
    path(
        "manage/",
        views.manage_return_list,
        name="manage_list",
    ),
    path(
        "manage/<int:return_request_id>/",
        views.manage_return_detail,
        name="manage_detail",
    ),
    path(
        "manage/<int:return_request_id>/review/",
        views.return_review,
        name="review",
    ),
    path(
        "manage/<int:return_request_id>/receive/",
        views.return_receive,
        name="receive",
    ),
    path(
        "manage/receipts/<int:receipt_id>/inspect/",
        views.return_inspect,
        name="inspect",
    ),
    path(
        "manage/restock/",
        views.return_restock,
        name="restock",
    ),
    path(
        "manage/<int:return_request_id>/settle/",
        views.return_settle,
        name="settle",
    ),
    path(
        "manage/<int:return_request_id>/close/",
        views.return_close,
        name="close",
    ),
]