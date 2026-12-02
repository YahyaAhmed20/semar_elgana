
import logging

from django.db import transaction

from .models import Category, ProductImage

logger = logging.getLogger(__name__)


def schedule_image_cleanup(image_name, storage):
    if not image_name:
        return

    def cleanup():
        try:
            category_uses_image = Category.objects.filter(
                image=image_name
            ).exists()

            product_uses_image = ProductImage.objects.filter(
                image=image_name
            ).exists()

            if not category_uses_image and not product_uses_image:
                storage.delete(image_name)

        except Exception:
            logger.exception(
                "Failed to clean up unused catalog image: %s",
                image_name,
            )

    transaction.on_commit(cleanup, robust=True)
