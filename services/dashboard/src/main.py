"""FastAPI dashboard application for DataBranch."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from common.config import get_settings
from common.logging_setup import get_logger, log_event
from dashboard.src.data import (
    get_data_commit_id,
    get_hourly_trips,
    get_revenue_by_payment_type,
    get_trip_distance_bins,
    is_ready,
)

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
def api_hourly_trips() -> list[dict[str, Any]]:
    """Return hourly trips dataset."""
    return get_hourly_trips()


@app.get("/api/revenue_by_payment_type")
def api_revenue_by_payment_type() -> list[dict[str, Any]]:
    """Return revenue by payment type dataset."""
    return get_revenue_by_payment_type()


@app.get("/api/trip_distance_bins")
def api_trip_distance_bins() -> list[dict[str, Any]]:
    """Return trip distance bins dataset."""
    return get_trip_distance_bins()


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
        },
    )
