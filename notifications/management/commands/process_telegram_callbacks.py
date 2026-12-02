import logging
import os
import time
from logging.handlers import RotatingFileHandler

from django.conf import settings
from django.core.management.base import BaseCommand

from notifications.services import process_telegram_callbacks

LOGGER_NAME = "notifications.telegram_callbacks"
_LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
_MAX_BYTES = 1_048_576
_BACKUP_COUNT = 3
_BACKOFF_CAP_SECONDS = 60.0
_HEARTBEAT_EVERY = 30


def _build_logger():
    logger = logging.getLogger(LOGGER_NAME)

    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False

    log_dir = os.path.join(str(settings.BASE_DIR), "logs")
    os.makedirs(log_dir, exist_ok=True)

    handler = RotatingFileHandler(
        os.path.join(log_dir, "telegram_callbacks.log"),
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))

    logger.addHandler(handler)

    return logger


class Command(BaseCommand):
    help = (
        "Poll Telegram getUpdates and process accept/reject callback queries. "
        "Use --loop for a continuous long-polling process."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
            help="Maximum number of updates to fetch per poll.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=0,
            help="getUpdates long-poll timeout in seconds (0 = no wait).",
        )
        parser.add_argument(
            "--loop",
            action="store_true",
            help="Run continuously (long-polling loop) until interrupted.",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=1.0,
            help="Base seconds to pause between polls in --loop mode.",
        )

    def handle(self, *args, **options):
        logger = _build_logger()

        limit = options["limit"]
        timeout = options["timeout"]
        base_sleep = options["sleep"]

        if not options["loop"]:
            result = process_telegram_callbacks(limit=limit, timeout=timeout)
            logger.info(
                "single-run processed=%s connected=%s",
                result["processed"],
                result["connected"],
            )
            self.stdout.write(
                f"Processed {result['processed']} Telegram callback query(ies)."
            )
            return

        logger.info(
            "loop started (limit=%s timeout=%s sleep=%s)",
            limit,
            timeout,
            base_sleep,
        )
        self.stdout.write("Telegram callback processor started (loop mode).")

        failures = 0
        iteration = 0

        try:
            while True:
                iteration += 1

                try:
                    result = process_telegram_callbacks(
                        limit=limit,
                        timeout=timeout,
                    )

                    if not result["connected"]:
                        failures += 1
                        delay = min(base_sleep * (2 ** failures), _BACKOFF_CAP_SECONDS)

                        logger.warning(
                            "network failure (failures=%s); retrying in %.1fs",
                            failures,
                            delay,
                        )

                        time.sleep(delay)
                        continue

                    failures = 0
                    processed = result["processed"]

                    if processed:
                        logger.info("processed=%s", processed)
                        self.stdout.write(f"Processed {processed} callback query(ies).")
                    elif iteration % _HEARTBEAT_EVERY == 0:
                        logger.info("heartbeat iteration=%s", iteration)

                    time.sleep(base_sleep)

                except Exception:
                    failures += 1
                    delay = min(base_sleep * (2 ** failures), _BACKOFF_CAP_SECONDS)

                    logger.exception(
                        "loop iteration failed (failures=%s); retrying in %.1fs",
                        failures,
                        delay,
                    )

                    time.sleep(delay)

        except KeyboardInterrupt:
            logger.info("loop stopped (KeyboardInterrupt)")
            self.stdout.write("Telegram callback processor stopped.")