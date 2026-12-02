
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.permissions import is_store_owner
from .models import DeliveryZone


def _require_store_owner(user):
    if not is_store_owner(user):
        raise PermissionDenied(
            "هذه العملية متاحة لمالك المتجر فقط."
        )


def _get_locked_zone(zone_id):
    zone = (
        DeliveryZone.objects.select_for_update()
        .filter(pk=zone_id)
        .first()
    )

    if zone is None:
        raise ValidationError("منطقة التوصيل غير موجودة.")

    return zone


def _validate_zone_data(data):
    normalized = {}

    allowed_fields = {
        "name",
        "delivery_fee",
        "minimum_order",
        "estimated_delivery_minutes",
    }

    invalid_fields = set(data) - allowed_fields

    if invalid_fields:
        raise ValidationError(
            f"حقول غير مسموح بتعديلها: {', '.join(sorted(invalid_fields))}"
        )

    for field, value in data.items():
        if field == "name":
            if not isinstance(value, str):
                raise ValidationError({
                    field: "اسم المنطقة يجب أن يكون نصًا."
                })

            value = value.strip()

            if not value:
                raise ValidationError({
                    field: "اسم المنطقة مطلوب."
                })

        elif field in {"delivery_fee", "minimum_order"}:
            if isinstance(value, (bool, float)):
                raise ValidationError({
                    field: "القيمة المالية غير صالحة."
                })

            if value == "" and field == "minimum_order":
                value = None

        elif field == "estimated_delivery_minutes":
            if value == "":
                value = None

            if isinstance(value, bool):
                raise ValidationError({
                    field: "مدة التوصيل غير صالحة."
                })

        normalized[field] = value

    return normalized


@transaction.atomic
def create_delivery_zone(
    *,
    user,
    name,
    delivery_fee,
    minimum_order=None,
    estimated_delivery_minutes=None,
):
    _require_store_owner(user)

    data = _validate_zone_data({
        "name": name,
        "delivery_fee": delivery_fee,
        "minimum_order": minimum_order,
        "estimated_delivery_minutes": estimated_delivery_minutes,
    })

    zone = DeliveryZone(**data)
    zone.full_clean()
    zone.save()

    return zone


@transaction.atomic
def update_delivery_zone(*, user, zone_id, **changes):
    _require_store_owner(user)

    if not changes:
        raise ValidationError("لم يتم إرسال بيانات للتحديث.")

    data = _validate_zone_data(changes)
    zone = _get_locked_zone(zone_id)

    for field, value in data.items():
        setattr(zone, field, value)

    zone.full_clean()
    zone.save()

    return zone


@transaction.atomic
def set_delivery_zone_active(*, user, zone_id, is_active):
    _require_store_owner(user)

    if not isinstance(is_active, bool):
        raise ValidationError({
            "is_active": "يجب أن تكون القيمة صحيحة أو خاطئة."
        })

    zone = _get_locked_zone(zone_id)
    zone.is_active = is_active
    zone.save(update_fields=["is_active", "updated_at"])

    return zone


@transaction.atomic
def activate_delivery_zone(*, user, zone_id):
    return set_delivery_zone_active(
        user=user,
        zone_id=zone_id,
        is_active=True,
    )


@transaction.atomic
def deactivate_delivery_zone(*, user, zone_id):
    return set_delivery_zone_active(
        user=user,
        zone_id=zone_id,
        is_active=False,
    )
