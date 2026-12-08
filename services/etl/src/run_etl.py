"""ETL runner stub (DuckDB transforms and gate implemented in M3/M4)."""

from __future__ import annotations

import argparse

from common.config import get_settings
from common.logging_setup import get_logger, log_event


def main() -> int:
    """Emit ETL startup log event and return 0 in M1 stub."""
    parser = argparse.ArgumentParser(description="DataBranch ETL runner")
    parser.add_argument("--branch", default="etl-stub")
    parser.add_argument("--merge-if-pass", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    logger = get_logger("etl")
    log_event(
        logger,
        "etl_started",
        branch=args.branch,
        merge_if_pass=args.merge_if_pass,
        git_sha=settings.git_sha,
        image_tag=settings.image_tag,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
