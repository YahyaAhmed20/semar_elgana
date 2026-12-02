from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect

from .models import CustomerProfile, User, UserRole


class SemarSocialAccountAdapter(DefaultSocialAccountAdapter):

    @staticmethod
    def normalize_email(email):
        return (email or "").strip().lower()

    def reject_login(self, request, message):
        messages.error(request, message)
        raise ImmediateHttpResponse(redirect("accounts:login"))

    def pre_social_login(self, request, sociallogin):

        # Only Google is permitted.
        if sociallogin.account.provider != "google":
            self.reject_login(
                request,
                "طريقة تسجيل الدخول هذه غير مسموح بها.",
            )

        # Block privileged users from connecting Google accounts.
        if request.user.is_authenticated:
            if request.user.role != UserRole.CUSTOMER:
                self.reject_login(
                    request,
                    "حسابات الإدارة والموظفين لا يمكن ربطها بـ Google.",
                )

        # Previously connected Google account.
        if sociallogin.is_existing:
            if sociallogin.user.role != UserRole.CUSTOMER:
                self.reject_login(
                    request,
                    "هذا الحساب غير مسموح له بتسجيل الدخول عبر Google.",
                )
            return

        email = self.normalize_email(sociallogin.user.email)

        verified_emails = {
            self.normalize_email(address.email)
            for address in sociallogin.email_addresses
            if address.verified
        }

        if not email or email not in verified_emails:
            self.reject_login(
                request,
                "يجب استخدام حساب Google ببريد إلكتروني موثّق.",
            )

        existing_user = (
            User.objects.filter(email__iexact=email)
            .only("pk", "role")
            .first()
        )

        if existing_user:
            # Connecting to another customer's account is not allowed.
            if (
                request.user.is_authenticated
                and existing_user.pk != request.user.pk
            ):
                self.reject_login(
                    request,
                    "هذا البريد مرتبط بحساب آخر.",
                )

            # Never match privileged accounts.
            if existing_user.role != UserRole.CUSTOMER:
                self.reject_login(
                    request,
                    "لا يمكن ربط حسابات الإدارة أو الموظفين عبر Google.",
                )

    def can_authenticate_by_email(self, login, email):
        # السماح بربط حسابات Google فقط
        if login.account.provider != "google":
            return False

        # احترام إعدادات allauth العامة
        if not super().can_authenticate_by_email(login, email):
            return False

        normalized_email = self.normalize_email(email)

        # التأكد أن Google أكد ملكية البريد
        verified = any(
            address.verified
            and self.normalize_email(address.email) == normalized_email
            for address in login.email_addresses
        )

        if not verified:
            return False

        # الربط مسموح لحساب عميل نشط موجود فقط
        return User.objects.filter(
            email__iexact=normalized_email,
            role=UserRole.CUSTOMER,
            is_active=True,
        ).exists()

    def populate_user(self, request, sociallogin, data):

        user = super().populate_user(request, sociallogin, data)

        user.email = self.normalize_email(user.email)
        user.role = UserRole.CUSTOMER

        return user

    @transaction.atomic
    def save_user(self, request, sociallogin, form=None):

        sociallogin.user.role = UserRole.CUSTOMER

        user = super().save_user(request, sociallogin, form)

        if user.role != UserRole.CUSTOMER:
            raise ValueError(
                "Google OAuth can only create customer accounts."
            )

        display_name = (
            user.get_full_name().strip()
            or user.email.partition("@")[0]
        )

        CustomerProfile.objects.get_or_create(
            user=user,
            defaults={"display_name": display_name},
        )

        return user