"""Structured JSON logging and Prometheus metrics definitions."""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

from prometheus_client import Counter, Gauge, Histogram

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter with trace/request correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        log_record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
            "module": record.module,
        }
        if hasattr(record, "extra_fields") and isinstance(record.extra_fields, dict):
            log_record.update(record.extra_fields)
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_record, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger to output structured JSON to stdout."""
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root_logger.handlers = [handler]


# ---------------------------------------------------------------------------
# Prometheus SLI / SLO & Business Metrics
# ---------------------------------------------------------------------------

HTTP_REQUESTS_TOTAL = Counter(
    "fxguard_http_requests_total",
    "Total number of HTTP requests categorized by method, endpoint, and status",
    ["method", "endpoint", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "fxguard_http_request_duration_seconds",
    "HTTP request latency histogram in seconds (SLI: p95 < 0.25s)",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

FX_SYNC_TOTAL = Counter(
    "fxguard_fx_sync_total",
    "Total exchange rate synchronization attempts by outcome (success, fallback, error)",
    ["outcome"],
)

FX_CIRCUIT_BREAKER_STATE = Gauge(
    "fxguard_circuit_breaker_state",
    "Circuit breaker state for external FX API (0=CLOSED/Healthy, 1=OPEN/Degraded, 2=HALF_OPEN)",
)

FX_RATE_GAUGE = Gauge(
    "fxguard_exchange_rate",
    "Current exchange rate relative to EUR",
    ["base_currency", "target_currency"],
)

FX_DLQ_DEPTH = Gauge(
    "fxguard_dlq_depth",
    "Number of failed alert deliveries currently waiting in the Dead-Letter Queue (SLI target: 0)",
)

FX_ALERTS_TRIGGERED_TOTAL = Counter(
    "fxguard_alerts_triggered_total",
    "Total alerts evaluated and triggered by rule type and delivery status",
    ["rule_type", "status"],
)

FX_BUDGET_UTILIZATION_RATIO = Gauge(
    "fxguard_budget_utilization_ratio",
    "Current budget utilization ratio (spent / limit) per budget ID and name",
    ["budget_id", "budget_name", "currency"],
)
