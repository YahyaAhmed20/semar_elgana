
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction

from .models import CustomerProfile, User, UserRole


@transaction.atomic
def create_customer(
    *,
    email: str,
    password: str,
    display_name: str = "",
    phone: str = "",
):
    """
    Create a customer account and profile atomically.

    Public registration always creates a CUSTOMER role.
    """
    normalized_email = (email or "").strip().lower()
    normalized_name = (display_name or "").strip()
    normalized_phone = (phone or "").strip()

    # Validate email
    if not normalized_email:
        raise ValidationError({
            "email": "البريد الإلكتروني مطلوب."
        })

    try:
        validate_email(normalized_email)
    except ValidationError as exc:
        raise ValidationError({
            "email": "صيغة البريد الإلكتروني غير صحيحة."
        }) from exc

    # Check for an existing account
    if User.objects.filter(email__iexact=normalized_email).exists():
        raise ValidationError({
            "email": "يوجد حساب مسجل بهذا البريد الإلكتروني."
        })

    # Build an unsaved user for password validation
    candidate = User(
        email=normalized_email,
        first_name=normalized_name,
        role=UserRole.CUSTOMER,
    )

    if not password:
        raise ValidationError({
            "password": "كلمة المرور مطلوبة."
        })

    # Use the validators configured in project/settings.py
    validate_password(password, user=candidate)

    try:
        user = User.objects.create_user(
            email=normalized_email,
            password=password,
            role=UserRole.CUSTOMER,
            first_name=normalized_name,
        )

        CustomerProfile.objects.create(
            user=user,
            display_name=normalized_name,
            phone=normalized_phone,
        )

    except IntegrityError as exc:
        raise ValidationError({
            "email": "تعذر إنشاء الحساب بهذا البريد. تحقق من البيانات وحاول مجددًا."
        }) from exc

    return user




@transaction.atomic
def update_customer_profile(*, user, **changes):
    """
    Update the authenticated customer's profile.
    Keep User.first_name synchronized with CustomerProfile.display_name.
    """
    if not user or not user.is_authenticated:
        raise PermissionDenied("يجب تسجيل الدخول أولاً.")

    if user.role != UserRole.CUSTOMER:
        raise PermissionDenied("هذه الخدمة متاحة للعملاء فقط.")

    allowed_fields = {"display_name", "phone"}

    invalid_fields = set(changes) - allowed_fields
    if invalid_fields:
        raise ValidationError(
            f"حقول غير مسموح بتعديلها: {', '.join(sorted(invalid_fields))}"
        )

    if not changes:
        raise ValidationError("لم يتم إرسال أي بيانات للتحديث.")

    normalized = {}

    for field, value in changes.items():
        if not isinstance(value, str):
            raise ValidationError({
                field: "القيمة يجب أن تكون نصًا."
            })

        value = value.strip()
        max_length = 150 if field == "display_name" else 30

        if len(value) > max_length:
            raise ValidationError({
                field: f"الحد الأقصى لهذا الحقل {max_length} حرفًا."
            })

        normalized[field] = value

    locked_user = User.objects.select_for_update().get(pk=user.pk)

    if locked_user.role != UserRole.CUSTOMER:
        raise PermissionDenied("هذه الخدمة متاحة للعملاء فقط.")

    profile = (
        CustomerProfile.objects.select_for_update()
        .filter(user=locked_user)
        .first()
    )

    if profile is None:
        raise ValidationError("ملف العميل غير موجود.")

    # Keep the account name synchronized with the profile name.
    if "display_name" in normalized:
        locked_user.first_name = normalized["display_name"]
        locked_user.save(update_fields=["first_name"])

    for field, value in normalized.items():
        setattr(profile, field, value)

    profile.save(update_fields=[*normalized.keys(), "updated_at"])

    return profile
