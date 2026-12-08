"""Unit tests for the M1 dashboard service."""

from __future__ import annotations

from fastapi.testclient import TestClient

from dashboard.src.main import APP_TITLE, app

client = TestClient(app)


def test_health_and_ready() -> None:
    """Health and readiness endpoints return 200 in sample mode."""
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["status"] == "ready"


def test_version_endpoint() -> None:
    """Version endpoint returns expected metadata keys."""
    resp = client.get("/version")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"git_sha", "image_tag", "built_at", "data_commit_id"}
    assert body["data_commit_id"] == "n/a"


def test_sample_api_endpoints() -> None:
    """Sample curated API endpoints return non-empty lists."""
    for path in (
        "/api/hourly_trips",
        "/api/revenue_by_payment_type",
        "/api/trip_distance_bins",
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
        assert len(resp.json()) > 0


def test_index_html() -> None:
    """Root page renders title, chart canvases, and vendored Chart.js."""
    resp = client.get("/")
    assert resp.status_code == 200
    assert APP_TITLE in resp.text
    assert "/static/chart.umd.min.js" in resp.text
    assert "hourlyTripsChart" in resp.text
