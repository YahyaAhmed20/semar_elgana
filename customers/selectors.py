from django.db.models import Q

from .models import Address


def get_customer_addresses(*, customer, active_only=False):
    queryset = (
        Address.objects
        .filter(user=customer)
        .select_related("delivery_zone")
    )

    if active_only:
        queryset = queryset.filter(
            is_active=True,
        ).filter(
            Q(delivery_zone__is_active=True) | Q(delivery_zone__isnull=True),
        )

    return queryset.order_by(
        "-is_default",
        "-updated_at",
        "-id",
    )


def get_customer_address_by_id(
    *,
    customer,
    address_id,
    active_only=False,
):
    queryset = (
        Address.objects
        .filter(
            pk=address_id,
            user=customer,
        )
        .select_related("delivery_zone")
    )

    if active_only:
        queryset = queryset.filter(
            is_active=True,
        ).filter(
            Q(delivery_zone__is_active=True) | Q(delivery_zone__isnull=True),
        )

    return queryset.first()