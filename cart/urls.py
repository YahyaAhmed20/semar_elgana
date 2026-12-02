
from django.urls import path

from . import views

app_name = "cart"

urlpatterns = [
    path("", views.cart_detail, name="detail"),
    path("add/", views.cart_add_item, name="add"),
    path(
        "item/<int:item_id>/update/",
        views.cart_update_item,
        name="update",
    ),
    path(
        "item/<int:item_id>/remove/",
        views.cart_remove_item,
        name="remove",
    ),
]
