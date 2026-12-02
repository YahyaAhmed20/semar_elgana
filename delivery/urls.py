
from django.urls import path

from . import views

app_name = "delivery"

urlpatterns = [
    path("", views.delivery_zone_list, name="list"),
    path("create/", views.delivery_zone_create, name="create"),
    path(
        "<int:zone_id>/edit/",
        views.delivery_zone_update,
        name="update",
    ),
    path(
        "<int:zone_id>/activate/",
        views.delivery_zone_activate,
        name="activate",
    ),
    path(
        "<int:zone_id>/deactivate/",
        views.delivery_zone_deactivate,
        name="deactivate",
    ),
]
