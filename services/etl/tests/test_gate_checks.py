"""Unit tests for ETL quality gate checks (pass and fail fixtures for every rule)."""

from __future__ import annotations

import pyarrow as pa

from etl.src.gate.checks import evaluate_gate, load_rules


def _passing_curated_tables() -> dict[str, pa.Table]:
    return {
        "hourly_trips": pa.table(
            {
                "pickup_hour": [8, 12],
                "trips": [600, 400],
                "avg_fare": [14.5, 16.0],
                "avg_distance": [2.8, 3.2],
            }
        ),
        "revenue_by_payment_type": pa.table(
            {
                "payment_type": ["Credit Card", "Cash"],
                "trips": [800, 200],
                "total_revenue": [12000.0, 2800.0],
            }
        ),
        "trip_distance_bins": pa.table(
            {
                "bin_label": ["0-1 mi", "1-3 mi"],
                "trips": [300, 700],
            }
        ),
    }


def _passing_metrics() -> dict[str, object]:
    return {
        "rows_raw": 1020,
        "rows_clean": 1000,
        "rows_rejected": 20,
        "rejected_by_reason": {"negative_fare": 20},
        "min_fare": 2.5,
        "max_distance": 18.4,
        "bad_time_order_count": 0,
        "duplicate_count": 2,
    }


def test_load_default_rules() -> None:
    """Bundled rules.yaml loads all expected thresholds."""
    rules = load_rules()
    assert rules["max_rejected_ratio"] == 0.05
    assert rules["max_duplicate_ratio"] == 0.01
    assert rules["min_fare_amount"] == 0
    assert rules["max_trip_distance"] == 200
    assert rules["max_bad_time_order_count"] == 0
    assert rules["max_table_shrink_ratio"] == 0.20


def test_gate_all_pass_with_and_without_baseline() -> None:
    """Valid curated tables and metrics pass every gate check."""
    rules = load_rules()
    tables = _passing_curated_tables()
    metrics = _passing_metrics()

    report_no_main = evaluate_gate(tables, metrics, rules, main_baseline=None)
    assert report_no_main["passed"] is True
    assert report_no_main["failed_rules"] == []
    shrink = next(c for c in report_no_main["checks"] if c["name"] == "max_table_shrink_ratio")
    assert shrink["skipped"] is True

    baseline = {"hourly_trips": 1000, "revenue_by_payment_type": 1000, "trip_distance_bins": 1000}
    report_with_main = evaluate_gate(tables, metrics, rules, main_baseline=baseline)
    assert report_with_main["passed"] is True
    assert report_with_main["failed_rules"] == []


def test_gate_fails_missing_table() -> None:
    """Missing required curated table fails required_curated_tables."""
    rules = load_rules()
    tables = _passing_curated_tables()
    del tables["trip_distance_bins"]
    report = evaluate_gate(tables, _passing_metrics(), rules)
    assert report["passed"] is False
    assert "required_curated_tables" in report["failed_rules"]


def test_gate_fails_schema_mismatch() -> None:
    """Wrong column set fails curated_schemas."""
    rules = load_rules()
    tables = _passing_curated_tables()
    tables["trip_distance_bins"] = pa.table({"wrong_col": ["0-1 mi"], "trips": [10]})
    report = evaluate_gate(tables, _passing_metrics(), rules)
    assert report["passed"] is False
    assert "curated_schemas" in report["failed_rules"]


def test_gate_fails_rejected_ratio() -> None:
    """Rejected ratio above 5% fails max_rejected_ratio."""
    rules = load_rules()
    metrics = {**_passing_metrics(), "rows_raw": 1000, "rows_clean": 900, "rows_rejected": 100}
    report = evaluate_gate(_passing_curated_tables(), metrics, rules)
    assert report["passed"] is False
    assert report["failed_rules"] == ["max_rejected_ratio"]


def test_gate_fails_duplicate_ratio() -> None:
    """Duplicate ratio above 1% fails max_duplicate_ratio."""
    rules = load_rules()
    metrics = {**_passing_metrics(), "rows_clean": 1000, "duplicate_count": 25}
    report = evaluate_gate(_passing_curated_tables(), metrics, rules)
    assert report["passed"] is False
    assert report["failed_rules"] == ["max_duplicate_ratio"]


def test_gate_fails_negative_min_fare() -> None:
    """Negative min_fare fails min_fare_amount."""
    rules = load_rules()
    metrics = {**_passing_metrics(), "min_fare": -3.5}
    report = evaluate_gate(_passing_curated_tables(), metrics, rules)
    assert report["passed"] is False
    assert report["failed_rules"] == ["min_fare_amount"]


def test_gate_fails_excessive_distance() -> None:
    """Distance above 200 miles fails max_trip_distance."""
    rules = load_rules()
    metrics = {**_passing_metrics(), "max_distance": 240.0}
    report = evaluate_gate(_passing_curated_tables(), metrics, rules)
    assert report["passed"] is False
    assert report["failed_rules"] == ["max_trip_distance"]


def test_gate_fails_bad_time_order() -> None:
    """Non-zero bad_time_order_count fails max_bad_time_order_count."""
    rules = load_rules()
    metrics = {**_passing_metrics(), "bad_time_order_count": 2}
    report = evaluate_gate(_passing_curated_tables(), metrics, rules)
    assert report["passed"] is False
    assert report["failed_rules"] == ["max_bad_time_order_count"]


def test_gate_fails_table_shrink() -> None:
    """Curated trips shrinking by >20% versus main fails max_table_shrink_ratio."""
    rules = load_rules()
    baseline = {"hourly_trips": 2000, "revenue_by_payment_type": 2000, "trip_distance_bins": 2000}
    report = evaluate_gate(_passing_curated_tables(), _passing_metrics(), rules, baseline)
    assert report["passed"] is False
    assert report["failed_rules"] == ["max_table_shrink_ratio"]
