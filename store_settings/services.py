import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction

from accounts.permissions import is_store_owner

from .models import StoreSettings

HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def get_store_settings():
    """
    Return the single active store settings, creating a default row if absent.

    Concurrent first-time creation is safe: if two requests race, the loser
    catches IntegrityError and re-fetches the winner's row.
    """

    settings = StoreSettings.objects.filter(is_active=True).first()

    if settings is not None:
        return settings

    try:
        with transaction.atomic():
            settings, _ = StoreSettings.objects.get_or_create(
                is_active=True,
                defaults={"store_name": "SEMAR"},
            )

        return settings

    except IntegrityError:
        return StoreSettings.objects.get(is_active=True)


def _validate_color(value, field_name):
    if not HEX_COLOR.match(value or ""):
        raise ValidationError(
            {field_name: "اللون يجب أن يكون بصيغة #RRGGBB."}
        )

    return value


def update_store_settings(*, actor, **fields):
    """
    Update the active store settings. Only store owners may update.
    """

    if not is_store_owner(actor):
        raise PermissionDenied("تعديل إعدادات المتجر متاح للمالك فقط.")

    settings = get_store_settings()

    allowed = {
        "store_name",
        "logo",
        "phone",
        "email",
        "address",
        "working_hours",
        "accepts_orders",
        "policies",
        "primary_color",
        "secondary_color",
    }

    unknown = set(fields) - allowed

    if unknown:
        raise ValidationError("حقول غير مدعومة في إعدادات المتجر.")

    if "accepts_orders" in fields and not isinstance(
        fields["accepts_orders"], bool
    ):
        raise ValidationError(
            {"accepts_orders": "القيمة يجب أن تكون منطقية (bool)."}
        )

    if "store_name" in fields:
        store_name = (fields["store_name"] or "").strip()

        if not store_name:
            raise ValidationError({"store_name": "اسم المتجر مطلوب."})

        fields["store_name"] = store_name

    if "primary_color" in fields:
        fields["primary_color"] = _validate_color(
            fields["primary_color"],
            "primary_color",
        )

    if "secondary_color" in fields:
        fields["secondary_color"] = _validate_color(
            fields["secondary_color"],
            "secondary_color",
        )

    if fields.get("email"):
        try:
            validate_email(fields["email"])
        except ValidationError:
            raise ValidationError(
                {"email": "البريد الإلكتروني غير صحيح."}
            )

    for name, value in fields.items():
        setattr(settings, name, value)

    settings.save()

    return settings