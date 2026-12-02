import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from notifications.services import process_due_telegram_logs

logger = logging.getLogger(__name__)

_BACKOFF_CAP_SECONDS = 60.0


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
        parser.add_argument(
            "--loop",
            action="store_true",
            help="Run continuously, processing due logs every cycle.",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=5.0,
            help="Base seconds to pause between cycles in --loop mode.",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        max_attempts = options["max_attempts"]

        if max_attempts is None:
            max_attempts = int(
                getattr(settings, "TELEGRAM_MAX_ATTEMPTS", 5)
            )

        if not options["loop"]:
            processed = process_due_telegram_logs(
                limit=limit,
                max_attempts=max_attempts,
            )

            self.stdout.write(
                f"Processed {processed} Telegram delivery log(s)."
            )
            return

        base_sleep = max(0.0, float(options["sleep"]))

        self.stdout.write("Telegram retry worker started (loop mode).")

        failures = 0

        try:
            while True:
                try:
                    processed = process_due_telegram_logs(
                        limit=limit,
                        max_attempts=max_attempts,
                    )

                    failures = 0

                    if processed:
                        self.stdout.write(
                            f"Processed {processed} Telegram delivery log(s)."
                        )

                except Exception:
                    failures += 1
                    logger.exception(
                        "Telegram retry cycle failed (failures=%s)",
                        failures,
                    )

                    if base_sleep:
                        delay = min(
                            base_sleep * (2 ** failures),
                            _BACKOFF_CAP_SECONDS,
                        )
                    else:
                        delay = _BACKOFF_CAP_SECONDS

                    time.sleep(delay)
                    continue

                time.sleep(base_sleep)

        except KeyboardInterrupt:
            self.stdout.write("Telegram retry worker stopped.")