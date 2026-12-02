from .models import UserRole


def has_role(user, *roles) -> bool:
    """تحقق موحد من أدوار العمل دون الاعتماد على إخفاء عناصر الواجهة."""
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.role in roles
    )


def is_customer(user) -> bool:
    return has_role(user, UserRole.CUSTOMER)


def is_store_owner(user) -> bool:
    return has_role(user, UserRole.STORE_OWNER)


def is_store_staff(user) -> bool:
    return has_role(user, UserRole.STAFF)


def is_platform_developer(user) -> bool:
    return has_role(user, UserRole.PLATFORM_DEVELOPER)
