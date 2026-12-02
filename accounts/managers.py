from django.contrib.auth.base_user import BaseUserManager


class UserManager(BaseUserManager):
    """Manager لمستخدم يعتمد البريد الإلكتروني كمعرّف تسجيل الدخول."""

    use_in_migrations = True

    @staticmethod
    def normalize_email_address(email: str) -> str:
        if not email:
            raise ValueError("يجب إدخال البريد الإلكتروني.")
        return email.strip().lower()

    def create_user(self, email, password=None, **extra_fields):
        email = self.normalize_email_address(email)

        if not password:
            raise ValueError("يجب إدخال كلمة مرور للمستخدم.")

        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("role", "platform_developer")

        if extra_fields.get("is_staff") is not True:
            raise ValueError("حساب superuser يجب أن يمتلك is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("حساب superuser يجب أن يمتلك is_superuser=True.")

        return self.create_user(email, password, **extra_fields)
