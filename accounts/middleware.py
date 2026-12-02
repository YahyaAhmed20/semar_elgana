from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from accounts.permissions import is_store_owner


class PermissionDeniedMiddleware:
    """
    Turn a STORE_OWNER's PermissionDenied into a friendly redirect to the home
    page with a message, instead of a raw 403 page. Access is still denied; no
    permission is granted. Customers and staff keep the original
    PermissionDenied (403) behaviour unchanged.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, PermissionDenied):
            return None

        user = getattr(request, "user", None)

        if not user or not user.is_authenticated or not is_store_owner(user):
            return None

        messages.error(request, "ليس لديك صلاحية الوصول إلى هذه الصفحة.")
        return redirect("catalog:home")