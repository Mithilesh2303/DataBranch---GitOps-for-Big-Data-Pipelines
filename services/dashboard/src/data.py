"""Data access helpers for the dashboard (sample data in M1, lakeFS in M3)."""

from __future__ import annotations

from typing import Any

SAMPLE_HOURLY_TRIPS: list[dict[str, Any]] = [
    {"pickup_hour": 0, "trips": 420, "avg_fare": 16.4, "avg_distance": 3.8},
    {"pickup_hour": 4, "trips": 190, "avg_fare": 18.1, "avg_distance": 4.9},
    {"pickup_hour": 8, "trips": 980, "avg_fare": 14.9, "avg_distance": 2.7},
    {"pickup_hour": 12, "trips": 1120, "avg_fare": 15.2, "avg_distance": 2.5},
    {"pickup_hour": 16, "trips": 1250, "avg_fare": 16.8, "avg_distance": 2.9},
    {"pickup_hour": 20, "trips": 1040, "avg_fare": 15.7, "avg_distance": 3.1},
]

SAMPLE_REVENUE_BY_PAYMENT: list[dict[str, Any]] = [
    {"payment_type": "Credit Card", "trips": 3850, "total_revenue": 64120.50},
    {"payment_type": "Cash", "trips": 1050, "total_revenue": 15280.00},
    {"payment_type": "No Charge", "trips": 65, "total_revenue": 0.00},
    {"payment_type": "Dispute", "trips": 35, "total_revenue": 410.25},
]

SAMPLE_DISTANCE_BINS: list[dict[str, Any]] = [
    {"bin_label": "0-1 mi", "trips": 1340},
    {"bin_label": "1-3 mi", "trips": 2110},
    {"bin_label": "3-5 mi", "trips": 890},
    {"bin_label": "5-10 mi", "trips": 480},
    {"bin_label": "10+ mi", "trips": 180},
]


def get_data_commit_id() -> str:
    """Return current lakeFS main commit ID ('n/a' before M3)."""
    return "n/a"


def get_hourly_trips() -> list[dict[str, Any]]:
    """Return hourly trip metrics."""
    return SAMPLE_HOURLY_TRIPS


def get_revenue_by_payment_type() -> list[dict[str, Any]]:
    """Return revenue grouped by payment type."""
    return SAMPLE_REVENUE_BY_PAYMENT


def get_trip_distance_bins() -> list[dict[str, Any]]:
    """Return trip counts bucketed by distance."""
    return SAMPLE_DISTANCE_BINS
