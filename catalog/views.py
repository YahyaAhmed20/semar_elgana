
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render

from .selectors import (
    get_active_category_by_slug,
    get_category_tree,
    get_featured_products,
    get_product_by_slug,
    get_products,
)
from store_settings.services import get_store_settings


def home(request):
    context = {
        "categories": get_category_tree(),
        "featured_products": get_featured_products(),
        "settings": get_store_settings(),
    }

    return render(request, "catalog/home.html", context)


def product_list(request, category_slug=None):
    search_query = request.GET.get("q", "").strip()

    category = None

    if category_slug:
        category = get_active_category_by_slug(category_slug)

        if category is None:
            raise Http404("التصنيف غير موجود.")

    products = get_products(
        category_slug=category_slug,
        search=search_query,
    )

    paginator = Paginator(products, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "categories": get_category_tree(),
        "category": category,
        "products": page_obj,
        "page_obj": page_obj,
        "search_query": search_query,
    }

    return render(
        request,
        "catalog/product_list.html",
        context,
    )


def product_detail(request, slug):
    product = get_product_by_slug(slug)

    if product is None:
        raise Http404("المنتج غير موجود.")

    context = {
        "product": product,
        "categories": get_category_tree(),
    }

    return render(
        request,
        "catalog/product_detail.html",
        context,
    )
