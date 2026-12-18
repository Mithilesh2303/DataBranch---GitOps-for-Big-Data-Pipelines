"""FastAPI dashboard application for DataBranchv2."""

from __future__ import annotations

import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from common.config import get_settings
from common.logging_setup import get_logger, log_event
from dashboard.src.data import (
    get_data_commit_id,
    get_hourly_trips,
    get_overview,
    get_revenue_by_payment_type,
    get_trip_distance_bins,
    is_ready,
    list_branches_summary,
)
from dashboard.src.telemetry import get_cluster_status, get_recent_logs

# Single constant for page title and visible header (easy 1-line demo change).
APP_TITLE = "DataBranch Live Analytics (Webhook Test)"

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = get_logger("dashboard")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Log startup event with build metadata."""
    settings = get_settings()
    log_event(
        logger,
        "app_started",
        git_sha=settings.git_sha,
        image_tag=settings.image_tag,
        built_at=settings.built_at,
    )
    yield


app = FastAPI(title=APP_TITLE, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
async def log_requests(request: Request, call_next: Any) -> Response:
    """Emit structured JSON log for every HTTP request."""
    start = time.perf_counter()
    response = await call_next(request)
    if request.url.path in ("/", "/static/app.js"):
        response.headers["Cache-Control"] = "no-store"
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    log_event(
        logger,
        "request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        duration_ms=duration_ms,
    )
    return response


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok"}


@app.get("/ready", response_model=None)
def ready() -> dict[str, str] | JSONResponse:
    """Readiness probe endpoint (checks lakeFS when configured)."""
    ok, mode = is_ready()
    if not ok:
        return JSONResponse(status_code=503, content={"status": "not_ready", "mode": mode})
    return {"status": "ready", "mode": mode}


@app.get("/version")
def version() -> dict[str, str]:
    """Return running code and data version metadata."""
    settings = get_settings()
    return {
        "git_sha": settings.git_sha,
        "image_tag": settings.image_tag,
        "built_at": settings.built_at,
        "data_commit_id": get_data_commit_id(),
    }


@app.get("/api/hourly_trips")
def api_hourly_trips(branch: str = Query(default="main")) -> list[dict[str, Any]]:
    """Return hourly trips dataset for the requested lakeFS branch."""
    try:
        return get_hourly_trips(branch=branch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/revenue_by_payment_type")
def api_revenue_by_payment_type(branch: str = Query(default="main")) -> list[dict[str, Any]]:
    """Return revenue by payment type dataset for the requested lakeFS branch."""
    try:
        return get_revenue_by_payment_type(branch=branch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/trip_distance_bins")
def api_trip_distance_bins(branch: str = Query(default="main")) -> list[dict[str, Any]]:
    """Return trip distance bins dataset for the requested lakeFS branch."""
    try:
        return get_trip_distance_bins(branch=branch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/overview")
def api_overview(branch: str = Query(default="main")) -> dict[str, Any]:
    """Return KPIs, provenance, quality metrics, and gate evaluation for a branch."""
    try:
        return get_overview(branch=branch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/branches")
def api_branches(limit: int = Query(default=15, ge=1, le=50)) -> dict[str, Any]:
    """List lakeFS branches with head commits and quality gate evaluations."""
    return list_branches_summary(limit=limit)


@app.get("/api/cluster")
def api_cluster() -> dict[str, Any]:
    """Return live Kubernetes workloads, KEDA HPA status, and platform health."""
    return get_cluster_status()


@app.get("/api/logs")
def api_logs(
    service: str | None = Query(default=None),
    event: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    """Query recent structured logs from Elasticsearch."""
    return get_recent_logs(service=service or None, event=event or None, limit=limit)


@app.get("/api/probe")
def api_probe() -> dict[str, Any]:
    """Lightweight probe endpoint used by the UI Zero-Downtime Rollout Monitor."""
    settings = get_settings()
    return {
        "ok": True,
        "pod": socket.gethostname(),
        "image_tag": settings.image_tag,
        "git_sha": settings.git_sha,
        "data_commit_id": get_data_commit_id(),
        "ts": time.time(),
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """Render the main dashboard HTML page."""
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_title": APP_TITLE,
            "git_sha": settings.git_sha,
            "image_tag": settings.image_tag,
            "built_at": settings.built_at,
            "data_commit_id": get_data_commit_id(),
            "pod_name": socket.gethostname(),
        },
    )
