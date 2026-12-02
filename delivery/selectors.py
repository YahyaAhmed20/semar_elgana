
from .models import DeliveryZone


def get_delivery_zones(*, active_only=False):
    queryset = DeliveryZone.objects.all()

    if active_only:
        queryset = queryset.filter(is_active=True)

    return queryset.order_by("name", "id")


def get_delivery_zone_by_id(*, zone_id, active_only=False):
    queryset = DeliveryZone.objects.filter(pk=zone_id)

    if active_only:
        queryset = queryset.filter(is_active=True)

    return queryset.first()
