"""Unit tests for the dashboard service (sample mode and lakeFS readiness)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from common import lakefs_utils
from dashboard.src.data import clear_cache
from dashboard.src.main import APP_TITLE, app

client = TestClient(app)


def test_health_and_ready(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Health and readiness return 200 in sample mode and 503 when lakeFS fails."""
    monkeypatch.delenv("LAKEFS_ACCESS_KEY", raising=False)
    monkeypatch.delenv("LAKEFS_SECRET_KEY", raising=False)

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready", "mode": "sample"}

    monkeypatch.setenv("LAKEFS_ACCESS_KEY", "test-key")
    monkeypatch.setenv("LAKEFS_SECRET_KEY", "test-secret")
    monkeypatch.setattr(lakefs_utils, "head_commit_id", lambda *_a, **_kw: "commit123")
    ready_lfs = client.get("/ready")
    assert ready_lfs.status_code == 200
    assert ready_lfs.json() == {"status": "ready", "mode": "lakefs"}

    def _boom(*_a, **_kw):  # type: ignore[no-untyped-def]
        raise lakefs_utils.LakeFSError("down")

    monkeypatch.setattr(lakefs_utils, "head_commit_id", _boom)
    not_ready = client.get("/ready")
    assert not_ready.status_code == 503


def test_version_endpoint(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Version endpoint returns expected metadata keys and lakeFS commit ID when enabled."""
    clear_cache()
    monkeypatch.delenv("LAKEFS_ACCESS_KEY", raising=False)
    monkeypatch.delenv("LAKEFS_SECRET_KEY", raising=False)

    resp = client.get("/version")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"git_sha", "image_tag", "built_at", "data_commit_id"}
    assert body["data_commit_id"] == "n/a"

    monkeypatch.setenv("LAKEFS_ACCESS_KEY", "test-key")
    monkeypatch.setenv("LAKEFS_SECRET_KEY", "test-secret")
    monkeypatch.setattr(lakefs_utils, "head_commit_id", lambda *_a, **_kw: "deadbeef1234")
    resp_lfs = client.get("/version")
    assert resp_lfs.status_code == 200
    assert resp_lfs.json()["data_commit_id"] == "deadbeef1234"


def test_sample_api_endpoints(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Sample curated API endpoints return non-empty lists."""
    monkeypatch.delenv("LAKEFS_ACCESS_KEY", raising=False)
    monkeypatch.delenv("LAKEFS_SECRET_KEY", raising=False)
    for path in (
        "/api/hourly_trips",
        "/api/revenue_by_payment_type",
        "/api/trip_distance_bins",
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
        assert len(resp.json()) > 0


def test_index_html(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Root page renders title, chart canvases, and vendored Chart.js."""
    monkeypatch.delenv("LAKEFS_ACCESS_KEY", raising=False)
    monkeypatch.delenv("LAKEFS_SECRET_KEY", raising=False)
    resp = client.get("/")
    assert resp.status_code == 200
    assert APP_TITLE in resp.text
    assert "/static/chart.umd.min.js" in resp.text
    assert "hourlyTripsChart" in resp.text
