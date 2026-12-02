
from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.inventory_list, name="list"),
    path("movements/", views.stock_movement_list, name="movements"),
    path("movements/create/", views.stock_movement_create, name="movement_create"),
    path(
        "variants/<int:variant_id>/threshold/",
        views.stock_threshold_update,
        name="threshold_update",
    ),
]
