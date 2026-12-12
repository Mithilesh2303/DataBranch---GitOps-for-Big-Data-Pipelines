"""ETL runner reading raw Parquet via DuckDB/lakeFS, cleaning, curating, gating, and merging."""

from __future__ import annotations

import argparse
import io
import json
import logging
import time
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq

from common import lakefs_utils, storage
from common.config import Settings, get_settings
from common.lakefs_utils import LakeFSError, LakeFSMergeConflictError
from common.logging_setup import get_logger, log_event
from common.schema import REQUIRED_COLUMNS
from etl.src.gate.checks import _table_trip_total, evaluate_gate, load_rules
from etl.src.transforms.clean import clean_trips
from etl.src.transforms.curate import build_curated_tables
from etl.src.transforms.quality import compute_quality_metrics


def _fetch_main_baseline(
    cfg: Settings,
    required_tables: list[str],
    s3_client: Any,
) -> dict[str, int] | None:
    """Return total trips per curated table currently on main, or None if absent."""
    baseline: dict[str, int] = {}
    for table_name in required_tables:
        key = f"main/curated/{table_name}/data.parquet"
        if not storage.object_exists(cfg.lakefs_repo, key, client=s3_client):
            continue
        raw_bytes = storage.get_bytes(cfg.lakefs_repo, key, client=s3_client)
        table = pq.read_table(io.BytesIO(raw_bytes))
        baseline[table_name] = _table_trip_total(table)
    return baseline or None


def _run_etl_attempt(
    branch: str,
    cfg: Settings,
    rules: dict[str, Any],
    main_baseline: dict[str, int] | None,
    logger: logging.Logger,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run clean, curate, quality, and gate evaluation on a lakeFS branch."""
    lakefs_utils.create_branch(branch, source="main", exist_ok=True, repo_name=cfg.lakefs_repo)
    log_event(logger, "branch_created", branch=branch, source="main")

    con = duckdb.connect()
    try:
        storage.configure_duckdb_lakefs(con, cfg)
        raw_glob = f"s3://{cfg.lakefs_repo}/{branch}/raw/**/*.parquet"
        cols = ", ".join(REQUIRED_COLUMNS)
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE raw_trips AS
            SELECT {cols} FROM read_parquet('{raw_glob}', union_by_name=true)
            """
        )

        clean_result = clean_trips(con)
        con.execute("DROP TABLE IF EXISTS raw_trips;")
        curated = build_curated_tables(con)
        metrics = compute_quality_metrics(con, clean_result)
    finally:
        con.close()

    s3 = storage.get_lakefs_s3_client(cfg)
    for table_name, arrow_table in curated.items():
        storage.put_parquet(
            arrow_table,
            bucket=cfg.lakefs_repo,
            key=f"{branch}/curated/{table_name}/data.parquet",
            client=s3,
        )

    storage.put_bytes(
        json.dumps(metrics, indent=2).encode("utf-8"),
        bucket=cfg.lakefs_repo,
        key=f"{branch}/curated/_quality/metrics.json",
        content_type="application/json",
        client=s3,
    )

    gate_eval = evaluate_gate(curated, metrics, rules, main_baseline=main_baseline)
    gate_report = {
        **gate_eval,
        "branch": branch,
        "metrics": metrics,
    }
    return gate_report, metrics


def run_etl(
    branch: str,
    merge_if_pass: bool = False,
    rules_path: str | None = None,
    report_path: str | None = None,
    settings: Settings | None = None,
) -> int:
    """Execute DataBranch ETL workflow and return 0 (pass), 2 (gate failed), or 1 (error)."""
    cfg = settings or get_settings()
    logger = get_logger("etl")
    started = time.monotonic()

    log_event(
        logger,
        "etl_started",
        branch=branch,
        merge_if_pass=merge_if_pass,
        git_sha=cfg.git_sha,
        image_tag=cfg.image_tag,
    )

    try:
        rules = load_rules(rules_path or cfg.gate_rules_path)
        lakefs_utils.ensure_repo(repo_name=cfg.lakefs_repo)
        s3 = storage.get_lakefs_s3_client(cfg)
        existing_branches = lakefs_utils.list_branches(prefix=branch, repo_name=cfg.lakefs_repo)
        if branch in existing_branches:
            ingest_commit = lakefs_utils.head_commit_id("main", repo_name=cfg.lakefs_repo)
            check_prefix = f"{branch}/raw/"
        else:
            ingest_commit = lakefs_utils.commit(
                "main",
                "ingest snapshot",
                repo_name=cfg.lakefs_repo,
            )
            check_prefix = "main/raw/"
        raw_keys = [
            k
            for k in storage.list_keys(prefix=check_prefix, bucket=cfg.lakefs_repo, client=s3)
            if k.endswith(".parquet")
        ]
        if not raw_keys:
            duration_s = round(time.monotonic() - started, 3)
            log_event(
                logger,
                "gate_result",
                passed=True,
                failed_rules=[],
                branch=branch,
                rows_clean=0,
                reason="no_raw_data",
            )
            log_event(logger, "etl_finished", branch=branch, duration_s=duration_s, rows_clean=0)
            return 0

        required_tables = list(rules.get("required_curated_tables", []))
        main_baseline = _fetch_main_baseline(cfg, required_tables, s3)

        gate_report: dict[str, Any] = {}
        metrics: dict[str, Any] = {}
        for attempt in range(2):
            attempt_branch = branch if attempt == 0 else f"{branch}-retry-{attempt}"
            gate_report, metrics = _run_etl_attempt(
                attempt_branch,
                cfg,
                rules,
                main_baseline,
                logger,
            )

            if report_path:
                out_file = Path(report_path)
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(json.dumps(gate_report, indent=2), encoding="utf-8")

            lakefs_utils.commit(
                attempt_branch,
                f"ETL run {attempt_branch} (ingest={ingest_commit[:8]})",
                repo_name=cfg.lakefs_repo,
            )

            if not gate_report["passed"]:
                break

            if not merge_if_pass:
                break

            try:
                merge_commit = ""
                for merge_try in range(3):
                    lakefs_utils.commit(
                        "main",
                        "ingest snapshot before merge",
                        repo_name=cfg.lakefs_repo,
                    )
                    try:
                        merge_commit = lakefs_utils.merge(
                            attempt_branch,
                            into="main",
                            repo_name=cfg.lakefs_repo,
                        )
                        break
                    except LakeFSError as merge_exc:
                        if "dirty branch" in str(merge_exc) and merge_try < 2:
                            time.sleep(0.5)
                            continue
                        raise
                log_event(
                    logger,
                    "branch_merged",
                    branch=attempt_branch,
                    into="main",
                    merge_commit=merge_commit,
                )
                break
            except LakeFSMergeConflictError as exc:
                log_event(
                    logger,
                    "merge_conflict_retry",
                    level=logging.WARNING,
                    branch=attempt_branch,
                    attempt=attempt + 1,
                    error=str(exc),
                )
                if attempt == 1:
                    raise

        duration_s = round(time.monotonic() - started, 3)
        log_event(
            logger,
            "etl_finished",
            branch=branch,
            duration_s=duration_s,
            rows_raw=metrics["rows_raw"],
            rows_clean=metrics["rows_clean"],
        )
        log_event(
            logger,
            "gate_result",
            passed=gate_report["passed"],
            failed_rules=gate_report["failed_rules"],
            checks=gate_report["checks"],
            branch=branch,
            rows_clean=metrics["rows_clean"],
        )
        return 0 if gate_report["passed"] else 2
    except Exception as exc:
        log_event(logger, "etl_failed", level=logging.ERROR, branch=branch, error=str(exc))
        return 1


def main() -> int:
    """CLI entrypoint matching Spec 5.3."""
    parser = argparse.ArgumentParser(description="DataBranch ETL runner")
    parser.add_argument("--branch", required=True, help="lakeFS branch name for this ETL run")
    parser.add_argument("--merge-if-pass", action="store_true", help="Merge to main on pass")
    parser.add_argument("--rules", default=None, help="Path to gate rules YAML")
    parser.add_argument("--report-path", default=None, help="Output path for JSON gate report")
    args = parser.parse_args()

    return run_etl(
        branch=args.branch,
        merge_if_pass=args.merge_if_pass,
        rules_path=args.rules,
        report_path=args.report_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
