from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from accounts.models import User, UserRole
from delivery.models import DeliveryZone

from .models import Address


def _require_customer(user):
    if not user or not user.is_authenticated:
        raise PermissionDenied("يجب تسجيل الدخول أولاً.")

    if user.role != UserRole.CUSTOMER:
        raise PermissionDenied("هذه الخدمة متاحة للعملاء فقط.")


def _validate_zone(zone):
    if zone is None:
        return None

    if not isinstance(zone, DeliveryZone) or not zone.pk:
        raise ValidationError("منطقة التوصيل غير صالحة.")

    active_zone = (
        DeliveryZone.objects.select_for_update()
        .filter(pk=zone.pk, is_active=True)
        .first()
    )

    if active_zone is None:
        raise ValidationError("منطقة التوصيل غير موجودة أو غير نشطة.")

    return active_zone


def _validate_boolean(value, field_name):
    if not isinstance(value, bool):
        raise ValidationError({
            field_name: "يجب أن تكون القيمة صحيحة أو خاطئة."
        })


def _normalize_address_data(data):
    normalized = {}

    for field in ("recipient_name", "phone", "address_details", "landmark"):
        if field in data:
            value = data[field]
            normalized[field] = value.strip() if isinstance(value, str) else value

    for field in ("recipient_name", "phone", "address_details"):
        if field in normalized and not normalized[field]:
            raise ValidationError({field: "هذا الحقل مطلوب."})

    return normalized


@transaction.atomic
def create_address(
    *,
    user,
    recipient_name,
    phone,
    address_details,
    delivery_zone=None,
    landmark="",
    is_default=False,
):
    _require_customer(user)

    locked_user = User.objects.select_for_update().get(pk=user.pk)

    delivery_zone = _validate_zone(delivery_zone)
    _validate_boolean(is_default, "is_default")

    data = _normalize_address_data({
        "recipient_name": recipient_name,
        "phone": phone,
        "address_details": address_details,
        "landmark": landmark,
    })

    if is_default:
        Address.objects.filter(
            user=locked_user,
            is_default=True,
        ).update(is_default=False)

    return Address.objects.create(
        user=locked_user,
        delivery_zone=delivery_zone,
        is_default=is_default,
        **data,
    )


@transaction.atomic
def update_address(*, user, address_id, **changes):
    _require_customer(user)

    allowed_fields = {
        "recipient_name",
        "phone",
        "delivery_zone",
        "address_details",
        "landmark",
        "is_default",
    }

    invalid_fields = set(changes) - allowed_fields
    if invalid_fields:
        raise ValidationError(
            f"حقول غير مسموح بتعديلها: {', '.join(sorted(invalid_fields))}"
        )

    if "is_default" in changes:
        _validate_boolean(changes["is_default"], "is_default")

    locked_user = User.objects.select_for_update().get(pk=user.pk)

    address = (
        Address.objects.select_for_update()
        .filter(pk=address_id, user=locked_user)
        .first()
    )

    if address is None:
        raise PermissionDenied("العنوان غير موجود أو لا تملك صلاحية تعديله.")

    if not address.is_active:
        raise ValidationError("لا يمكن تعديل عنوان غير نشط.")

    data = _normalize_address_data(changes)

    if "delivery_zone" in changes:
        address.delivery_zone = _validate_zone(changes["delivery_zone"])

    if changes.get("is_default") is True:
        Address.objects.filter(
            user=locked_user,
            is_default=True,
        ).exclude(pk=address.pk).update(is_default=False)

    for field, value in data.items():
        setattr(address, field, value)

    if "is_default" in changes:
        address.is_default = bool(changes["is_default"])

    address.save()
    return address


@transaction.atomic
def set_default_address(*, user, address_id):
    _require_customer(user)

    locked_user = User.objects.select_for_update().get(pk=user.pk)

    address = (
        Address.objects.select_for_update()
        .filter(
            pk=address_id,
            user=locked_user,
            is_active=True,
        )
        .first()
    )

    if address is None:
        raise PermissionDenied("العنوان غير موجود أو غير متاح.")

    address.delivery_zone = _validate_zone(address.delivery_zone)

    Address.objects.filter(
        user=locked_user,
        is_default=True,
    ).exclude(pk=address.pk).update(is_default=False)

    address.is_default = True
    address.save(update_fields=["is_default", "updated_at"])

    return address


@transaction.atomic
def deactivate_address(*, user, address_id):
    _require_customer(user)

    locked_user = User.objects.select_for_update().get(pk=user.pk)

    address = (
        Address.objects.select_for_update()
        .filter(pk=address_id, user=locked_user)
        .first()
    )

    if address is None:
        raise PermissionDenied("العنوان غير موجود أو لا تملك صلاحية تعديله.")

    address.is_active = False
    address.is_default = False
    address.save(update_fields=["is_active", "is_default", "updated_at"])

    return address