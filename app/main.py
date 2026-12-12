"""FastAPI application entrypoint with request correlation middleware and Prometheus `/metrics`."""

import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.routes import router as api_router
from app.config import settings
from app.database import Base, engine
from app.observability import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    configure_logging,
    request_id_ctx,
)

configure_logging(settings.log_level)

TEMPLATE_PATH = Path(__file__).parent / "templates" / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Ensure database schema is initialized on application startup."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="FxGuard – Multi-Currency Expense, FX Volatility & Resilient Alerting API",
    description=(
        "Cloud & DevOps MSc project demonstrating multi-currency budget exposure analytics, "
        "ECB exchange rate synchronization with Circuit Breaker + Redis LKG fallback, "
        "and Dead-Letter Queue (DLQ) self-healing alert delivery."
    ),
    version=settings.app_version,
    lifespan=lifespan,
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
    """Attach correlation `X-Request-ID` header and record Prometheus RED metrics."""
    req_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    token = request_id_ctx.set(req_id)
    start_time = time.perf_counter()
    status_code = 500

    try:
        response: Response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = req_id
        return response
    finally:
        duration = time.perf_counter() - start_time
        path = request.url.path
        if path != "/metrics":
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                endpoint=path,
                status=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                endpoint=path,
            ).observe(duration)
        request_id_ctx.reset(token)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def serve_dashboard() -> HTMLResponse:
    """Serve the embedded FinOps & Chaos Recovery dashboard UI."""
    return HTMLResponse(content=TEMPLATE_PATH.read_text(encoding="utf-8"))


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    """Expose Prometheus text-format metrics for scraping."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.include_router(api_router)
