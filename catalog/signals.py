
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .image_cleanup import schedule_image_cleanup
from .models import Category, ProductImage


def _remember_previous_image(sender, instance):
    instance._previous_image_name = None
    instance._previous_image_storage = None

    if not instance.pk:
        return

    previous_image_name = (
        sender.objects
        .filter(pk=instance.pk)
        .values_list("image", flat=True)
        .first()
    )

    if previous_image_name:
        instance._previous_image_name = previous_image_name
        instance._previous_image_storage = (
            instance._meta.get_field("image").storage
        )


def _schedule_replaced_image_cleanup(instance):
    old_name = getattr(instance, "_previous_image_name", None)
    old_storage = getattr(instance, "_previous_image_storage", None)

    new_name = instance.image.name if instance.image else None

    if old_name and old_name != new_name:
        schedule_image_cleanup(old_name, old_storage)


@receiver(pre_save, sender=Category)
def remember_category_image(sender, instance, **kwargs):
    _remember_previous_image(sender, instance)


@receiver(post_save, sender=Category)
def cleanup_replaced_category_image(sender, instance, **kwargs):
    _schedule_replaced_image_cleanup(instance)


@receiver(pre_save, sender=ProductImage)
def remember_product_image(sender, instance, **kwargs):
    _remember_previous_image(sender, instance)


@receiver(post_save, sender=ProductImage)
def cleanup_replaced_product_image(sender, instance, **kwargs):
    _schedule_replaced_image_cleanup(instance)


@receiver(post_delete, sender=Category)
def cleanup_category_image(sender, instance, **kwargs):
    if instance.image:
        schedule_image_cleanup(
            instance.image.name,
            instance.image.storage,
        )


@receiver(post_delete, sender=ProductImage)
def cleanup_product_image(sender, instance, **kwargs):
    if instance.image:
        schedule_image_cleanup(
            instance.image.name,
            instance.image.storage,
        )
