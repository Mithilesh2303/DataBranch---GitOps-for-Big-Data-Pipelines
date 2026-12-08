"""Producer service stub (full Kafka replay implemented in M3)."""

from __future__ import annotations

from common.config import get_settings
from common.logging_setup import get_logger, log_event


def main() -> None:
    """Emit startup log event and exit cleanly in M1 stub."""
    settings = get_settings()
    logger = get_logger("producer")
    log_event(
        logger,
        "app_started",
        git_sha=settings.git_sha,
        image_tag=settings.image_tag,
        topic=settings.kafka_topic,
        rate_per_sec=settings.rate_per_sec,
    )


if __name__ == "__main__":
    main()
