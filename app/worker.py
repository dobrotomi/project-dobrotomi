"""Background worker daemon for periodic FX synchronization, rule evaluation, and DLQ auto-replay."""

import logging
import signal
import sys
import time

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.observability import configure_logging
from app.services.alerting import alerting_service
from app.services.fx_provider import fx_service

configure_logging(settings.log_level)
logger = logging.getLogger("fxguard.worker")

_running = True


def _handle_signal(signum: int, _frame) -> None:  # type: ignore[no-untyped-def]
    global _running
    logger.info("Received signal %d, initiating graceful worker shutdown...", signum)
    _running = False


def run_worker_cycle() -> None:
    """Execute a single background synchronization, alert evaluation, and DLQ recovery cycle."""
    with SessionLocal() as db:
        sync_info = fx_service.sync_rates(db, base="EUR")
        logger.info(
            "Worker FX sync completed (source=%s, stale=%s, breaker=%s)",
            sync_info["source"],
            sync_info["stale"],
            sync_info["circuit_breaker"],
        )

        triggered = alerting_service.evaluate_all_rules(db)
        if triggered:
            logger.info("Worker triggered %d alert event(s)", len(triggered))

        dlq_depth = alerting_service.get_dlq_depth()
        if dlq_depth > 0 and not alerting_service.is_webhook_chaos_active():
            replay_stats = alerting_service.replay_dlq(db)
            logger.info("Worker auto-replayed DLQ items: %s", replay_stats)


def main() -> None:
    """Entrypoint for the `fx-worker` container."""
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    Base.metadata.create_all(bind=engine)
    logger.info(
        "Starting FxGuard background worker (poll_interval=%ds)",
        settings.worker_poll_interval_seconds,
    )

    while _running:
        try:
            run_worker_cycle()
        except Exception as exc:
            logger.exception("Unhandled error during worker cycle: %s", exc)
        time.sleep(settings.worker_poll_interval_seconds)

    logger.info("FxGuard background worker stopped cleanly.")
    sys.exit(0)


if __name__ == "__main__":
    main()
