
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .forms import CustomerRegistrationForm
from .services import create_customer


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("/")

    form = CustomerRegistrationForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data

        try:
            create_customer(
                email=data["email"],
                password=data["password1"],
                display_name=data["display_name"],
                phone=data.get("phone", ""),
            )

        except ValidationError as exc:
            if hasattr(exc, "error_dict"):
                for field, errors in exc.error_dict.items():
                    target = field if field in form.fields else None
                    for error in errors:
                        form.add_error(target, error)
            else:
                form.add_error(None, exc)

        else:
            messages.success(
                request,
                "تم إنشاء حسابك بنجاح. يمكنك تسجيل الدخول الآن.",
            )
            return redirect("accounts:login")

    return render(
        request,
        "accounts/register.html",
        {"form": form},
    )
