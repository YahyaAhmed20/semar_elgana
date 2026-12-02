from django.urls import path

from . import views

app_name = "store_settings"

urlpatterns = [
    path("", views.public_store_settings, name="public"),
    path("edit/", views.store_settings_edit, name="edit"),
]