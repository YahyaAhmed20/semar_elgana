from django.urls import path

from . import views

app_name = "commissions"

urlpatterns = [
    path("", views.developer_dashboard, name="dashboard"),
]