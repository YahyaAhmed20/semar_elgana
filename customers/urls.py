
from django.urls import path

from . import views

app_name = "customers"

urlpatterns = [
    path("", views.address_list, name="list"),
    path("create/", views.address_create, name="create"),
    path("<int:address_id>/edit/", views.address_update, name="update"),
    path(
        "<int:address_id>/default/",
        views.address_set_default,
        name="set_default",
    ),
    path(
        "<int:address_id>/deactivate/",
        views.address_deactivate,
        name="deactivate",
    ),
]
