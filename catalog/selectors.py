from django.db.models import Prefetch, Q

from .models import Category, Product, ProductImage, ProductVariant


def _get_visible_category_ids():
    """
    Return active categories whose entire ancestor chain is active.
    Supports deeply nested category trees without recursion.
    """

    categories = dict(
        Category.objects
        .filter(is_active=True)
        .values_list("id", "parent_id")
    )

    visible_ids = set()

    for category_id in categories:
        current_id = category_id
        path = []
        visited = set()

        while (
            current_id in categories
            and current_id not in visible_ids
            and current_id not in visited
        ):
            visited.add(current_id)
            path.append(current_id)

            parent_id = categories[current_id]

            if parent_id is None:
                visible_ids.update(path)
                break

            current_id = parent_id

        if current_id in visible_ids:
            visible_ids.update(path)

    return visible_ids


def get_active_categories():
    visible_ids = _get_visible_category_ids()

    return (
        Category.objects
        .filter(pk__in=visible_ids)
        .select_related("parent")
        .order_by("display_order", "name")
    )


def get_category_tree():
    categories = list(get_active_categories())

    nodes = {
        category.pk: category
        for category in categories
    }

    roots = []

    for category in categories:
        category.active_children = []

    for category in categories:
        if category.parent_id is None:
            roots.append(category)
        else:
            parent = nodes.get(category.parent_id)

            if parent is not None:
                parent.active_children.append(category)

    return roots


def get_active_category_by_slug(slug):
    visible_ids = _get_visible_category_ids()

    return (
        Category.objects
        .filter(
            slug=slug,
            pk__in=visible_ids,
        )
        .select_related("parent")
        .first()
    )


def get_product_queryset():
    available_variants = (
        ProductVariant.objects
        .filter(is_available=True)
        .order_by("display_order", "id")
    )

    return (
        Product.objects
        .filter(
            is_active=True,
            category_id__in=_get_visible_category_ids(),
            variants__is_available=True,
        )
        .select_related("category")
        .prefetch_related(
            "images",
            Prefetch(
                "variants",
                queryset=available_variants,
                to_attr="available_variants",
            ),
        )
        .distinct()
        .order_by("display_order", "name")
    )


def get_products(
    *,
    category_slug=None,
    search=None,
    featured=None,
):
    queryset = get_product_queryset()

    if category_slug:
        queryset = queryset.filter(
            category__slug=category_slug
        )

    if search:
        search = search.strip()

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(category__name__icontains=search)
            )

    if featured is True:
        queryset = queryset.filter(is_featured=True)

    elif featured is False:
        queryset = queryset.filter(is_featured=False)

    return queryset


def get_product_by_slug(slug):
    return (
        get_product_queryset()
        .filter(slug=slug)
        .first()
    )


def get_featured_products(limit=8):
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        limit = 8

    return get_products(featured=True)[:limit]


# ---------------------------------------------------------------------------
# Management selectors (لقراءة فقط، تشمل غير النشط — لا منطق أعمال)
# ---------------------------------------------------------------------------


def get_all_categories_for_management():
    return (
        Category.objects
        .select_related("parent")
        .order_by("display_order", "name")
    )


def get_category_by_id_for_management(category_id):
    return (
        Category.objects
        .select_related("parent")
        .filter(pk=category_id)
        .first()
    )


def get_all_products_for_management():
    return (
        Product.objects
        .select_related("category")
        .prefetch_related("variants", "images")
        .order_by("display_order", "name")
    )


def get_product_by_id_for_management(product_id):
    return (
        Product.objects
        .filter(pk=product_id)
        .select_related("category")
        .prefetch_related(
            Prefetch(
                "variants",
                queryset=ProductVariant.objects.order_by("display_order", "id"),
            ),
            "images",
        )
        .first()
    )


def get_variant_by_id_for_management(variant_id):
    return (
        ProductVariant.objects
        .select_related("product")
        .filter(pk=variant_id)
        .first()
    )


def get_image_by_id_for_management(image_id):
    return (
        ProductImage.objects
        .select_related("product")
        .filter(pk=image_id)
        .first()
    )