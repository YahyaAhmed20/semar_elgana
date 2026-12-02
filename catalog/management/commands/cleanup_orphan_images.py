
import logging
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from catalog.models import Category, ProductImage

logger = logging.getLogger(__name__)

IMAGE_PREFIXES = (
    "catalog/categories/",
    "catalog/products/",
)


class Command(BaseCommand):
    help = "Find and optionally delete old unreferenced catalog images."

    def add_arguments(self, parser):
        parser.add_argument(
            "--age-hours",
            type=int,
            default=24,
            help="Minimum age in hours before an orphan image is eligible.",
        )
        parser.add_argument(
            "--delete",
            action="store_true",
            help="Actually delete eligible orphan images.",
        )

    def handle(self, *args, **options):
        age_hours = options["age_hours"]
        delete_files = options["delete"]

        if age_hours < 1:
            raise CommandError("--age-hours must be at least 1.")

        cutoff = timezone.now() - timedelta(hours=age_hours)

        storages = {
            id(model._meta.get_field("image").storage):
            model._meta.get_field("image").storage
            for model in (Category, ProductImage)
        }

        scanned = 0
        orphaned = 0
        deleted = 0
        errors = 0

        for storage in storages.values():
            for prefix in IMAGE_PREFIXES:
                try:
                    _, files = storage.listdir(prefix)
                except FileNotFoundError:
                    continue
                except Exception:
                    errors += 1
                    logger.exception(
                        "Could not list catalog image directory: %s",
                        prefix,
                    )
                    continue

                for filename in files:
                    relative_name = f"{prefix}{filename}"
                    scanned += 1

                    try:
                        modified = storage.get_modified_time(relative_name)

                        if modified >= cutoff:
                            continue

                        category_uses = Category.objects.filter(
                            image=relative_name
                        ).exists()

                        product_uses = ProductImage.objects.filter(
                            image=relative_name
                        ).exists()

                        if category_uses or product_uses:
                            continue

                        orphaned += 1

                        if delete_files:
                            storage.delete(relative_name)
                            deleted += 1
                            self.stdout.write(
                                self.style.SUCCESS(
                                    f"Deleted: {relative_name}"
                                )
                            )
                        else:
                            self.stdout.write(
                                f"Would delete: {relative_name}"
                            )

                    except Exception:
                        errors += 1
                        logger.exception(
                            "Failed to inspect catalog image: %s",
                            relative_name,
                        )

        mode = "Deletion" if delete_files else "Dry run"
        self.stdout.write(
            f"{mode} completed. "
            f"Scanned: {scanned}, "
            f"Orphaned: {orphaned}, "
            f"Deleted: {deleted}, "
            f"Errors: {errors}"
        )
