from .models import StoreSettings


def get_active_store_settings():
    return StoreSettings.objects.filter(is_active=True).first()