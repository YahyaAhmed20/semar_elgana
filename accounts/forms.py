
from django import forms
from django.contrib.auth.forms import ReadOnlyPasswordHashField
from django.contrib.auth.password_validation import validate_password

from .models import User, UserRole


class CustomerRegistrationForm(forms.Form):
    email = forms.EmailField(
        label="البريد الإلكتروني",
        max_length=254,
    )
    display_name = forms.CharField(
        label="الاسم",
        max_length=150,
    )
    phone = forms.CharField(
        label="رقم الهاتف",
        max_length=30,
        required=False,
    )
    password1 = forms.CharField(
        label="كلمة المرور",
        strip=False,
        widget=forms.PasswordInput,
    )
    password2 = forms.CharField(
        label="تأكيد كلمة المرور",
        strip=False,
        widget=forms.PasswordInput,
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "يوجد حساب مسجل بهذا البريد الإلكتروني."
            )

        return email

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")

        if password1 and password2 and password1 != password2:
            raise forms.ValidationError(
                "كلمتا المرور غير متطابقتين."
            )

        return password2

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password1")

        if password:
            candidate = User(
                email=cleaned_data.get("email", ""),
                first_name=cleaned_data.get("display_name", ""),
                role=UserRole.CUSTOMER,
            )
            validate_password(password, user=candidate)

        return cleaned_data


class UserCreationForm(forms.ModelForm):
    password1 = forms.CharField(
        label="كلمة المرور",
        widget=forms.PasswordInput,
        strip=False,
    )
    password2 = forms.CharField(
        label="تأكيد كلمة المرور",
        widget=forms.PasswordInput,
        strip=False,
    )

    class Meta:
        model = User
        fields = (
            "email",
            "role",
            "first_name",
            "last_name",
            "is_staff",
            "is_superuser",
        )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "يوجد حساب بهذا البريد الإلكتروني."
            )

        return email

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")

        if password1 and password2 and password1 != password2:
            raise forms.ValidationError(
                "كلمتا المرور غير متطابقتين."
            )

        if password2:
            candidate = self.instance
            candidate.email = self.cleaned_data.get("email", "")
            candidate.first_name = self.cleaned_data.get("first_name", "")
            validate_password(password2, user=candidate)

        return password2

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])

        if commit:
            user.save()
            self.save_m2m()

        return user


class UserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField(
        label="كلمة المرور",
        help_text=(
            "كلمات المرور لا يمكن عرضها؛ "
            "يمكن تغييرها من نموذج تغيير كلمة المرور."
        ),
    )

    class Meta:
        model = User
        fields = "__all__"



from django.contrib.auth.forms import AuthenticationForm


class EmailAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        label="البريد الإلكتروني",
        widget=forms.EmailInput(attrs={
            "autocomplete": "email",
        }),
    )
