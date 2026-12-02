import logging

from django.conf import settings
from django.core.management.base import BaseCommand

from notifications.services import process_due_telegram_logs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process due Telegram delivery logs (retry pending/failed)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=50,
            help="Maximum number of logs to consider in this run.",
        )
        parser.add_argument(
            "--max-attempts",
            type=int,
            default=None,
            help="Override the maximum attempts per log.",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        max_attempts = options["max_attempts"]

        if max_attempts is None:
            max_attempts = int(
                getattr(settings, "TELEGRAM_MAX_ATTEMPTS", 5)
            )

        processed = process_due_telegram_logs(
            limit=limit,
            max_attempts=max_attempts,
        )

        self.stdout.write(
            f"Processed {processed} Telegram delivery log(s)."
        )