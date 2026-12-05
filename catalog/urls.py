
from django.urls import path

from . import management_views, views

app_name = "catalog"

urlpatterns = [
    path("", views.home, name="home"),
    path(
        "products/",
        views.product_list,
        name="product_list",
    ),
    path(
        "products/<str:slug>/",
        views.product_detail,
        name="product_detail",
    ),
    path(
        "categories/<str:category_slug>/",
        views.product_list,
        name="category_products",
    ),
    # إدارة الكتالوج (لمالك المتجر فقط)
    path("manage/", management_views.manage_dashboard, name="manage_dashboard"),
    path(
        "manage/categories/",
        management_views.manage_category_list,
        name="manage_category_list",
    ),
    path(
        "manage/categories/create/",
        management_views.manage_category_create,
        name="manage_category_create",
    ),
    path(
        "manage/categories/<int:category_id>/edit/",
        management_views.manage_category_update,
        name="manage_category_update",
    ),
    path(
        "manage/categories/<int:category_id>/delete/",
        management_views.manage_category_delete,
        name="manage_category_delete",
    ),
    path(
        "manage/products/",
        management_views.manage_product_list,
        name="manage_product_list",
    ),
    path(
        "manage/products/create/",
        management_views.manage_product_create,
        name="manage_product_create",
    ),
    path(
        "manage/products/<int:product_id>/edit/",
        management_views.manage_product_update,
        name="manage_product_update",
    ),
    path(
        "manage/products/<int:product_id>/delete/",
        management_views.manage_product_delete,
        name="manage_product_delete",
    ),
    path(
        "manage/products/<int:product_id>/variants/",
        management_views.manage_variant_list,
        name="manage_variant_list",
    ),
    path(
        "manage/products/<int:product_id>/variants/create/",
        management_views.manage_variant_create,
        name="manage_variant_create",
    ),
    path(
        "manage/variants/<int:variant_id>/edit/",
        management_views.manage_variant_update,
        name="manage_variant_update",
    ),
    path(
        "manage/variants/<int:variant_id>/toggle/",
        management_views.manage_variant_toggle,
        name="manage_variant_toggle",
    ),
    path(
        "manage/products/<int:product_id>/images/create/",
        management_views.manage_image_create,
        name="manage_image_create",
    ),
    path(
        "manage/images/<int:image_id>/edit/",
        management_views.manage_image_update,
        name="manage_image_update",
    ),
    path(
        "manage/images/<int:image_id>/delete/",
        management_views.manage_image_delete,
        name="manage_image_delete",
    ),
]
