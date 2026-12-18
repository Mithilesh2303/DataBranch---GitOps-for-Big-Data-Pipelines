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
    assert "rejectReasonsChart" in resp.text
    assert "probeLatencyChart" in resp.text


def test_overview_branches_and_probe(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Overview, branches, cluster, logs, and probe endpoints work in sample/local mode."""
    clear_cache()
    monkeypatch.delenv("LAKEFS_ACCESS_KEY", raising=False)
    monkeypatch.delenv("LAKEFS_SECRET_KEY", raising=False)
    monkeypatch.delenv("ELASTICSEARCH_URL", raising=False)
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    ov_body = ov.json()
    assert ov_body["branch"] == "main"
    assert ov_body["mode"] == "sample"
    assert ov_body["kpis"]["total_trips"] > 0
    assert ov_body["gate"]["passed"] is True

    br = client.get("/api/branches")
    assert br.status_code == 200
    assert br.json()["branches"][0]["name"] == "main"

    bad = client.get("/api/overview?branch=bad;branch")
    assert bad.status_code == 400

    cl = client.get("/api/cluster")
    assert cl.status_code == 200
    assert cl.json()["k8s_available"] is False

    lg = client.get("/api/logs")
    assert lg.status_code == 200
    assert lg.json()["available"] is False

    pr = client.get("/api/probe")
    assert pr.status_code == 200
    assert pr.json()["ok"] is True
    assert "pod" in pr.json()


def test_evaluate_metrics_gate_failures() -> None:
    """Gate helper flags negative fare and high rejected ratio properly."""
    from dashboard.src.data import evaluate_metrics_gate

    bad_commit = evaluate_metrics_gate(
        {
            "rows_raw": 1000,
            "rows_clean": 990,
            "rows_rejected": 10,
            "min_fare": -12.5,
            "max_distance": 15.0,
            "bad_time_order_count": 0,
            "duplicate_count": 0,
        }
    )
    assert bad_commit["passed"] is False
    assert "min_fare_amount" in bad_commit["failed_rules"]

    bad_data = evaluate_metrics_gate(
        {
            "rows_raw": 1000,
            "rows_clean": 800,
            "rows_rejected": 200,
            "min_fare": 2.0,
            "max_distance": 15.0,
            "bad_time_order_count": 0,
            "duplicate_count": 0,
        }
    )
    assert bad_data["passed"] is False
    assert "max_rejected_ratio" in bad_data["failed_rules"]
