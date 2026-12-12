"""Alerting evaluation engine with Redis Dead-Letter Queue (DLQ) and automated replay."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.database import get_redis
from app.models import AlertEvent, AlertRule, Budget
from app.observability import FX_ALERTS_TRIGGERED_TOTAL, FX_DLQ_DEPTH
from app.services.analytics import compute_budget_summary
from app.services.fx_provider import fx_service

logger = logging.getLogger(__name__)

DLQ_REDIS_KEY = "fxguard:alerts:dlq"
CHAOS_WEBHOOK_KEY = "fxguard:chaos:webhook_outage"


class AlertingService:
    """Evaluates FX and budget alert rules, delivers webhooks, and manages the Redis DLQ."""

    def __init__(self) -> None:
        self.simulate_webhook_outage: bool = False

    def set_webhook_chaos(self, enabled: bool) -> None:
        """Enable or disable simulated webhook delivery outage (forces alerts into DLQ)."""
        self.simulate_webhook_outage = enabled
        redis_client = get_redis()
        redis_client.set(CHAOS_WEBHOOK_KEY, "1" if enabled else "0")
        logger.warning("Chaos Webhook Outage simulation set to: %s", enabled)

    def is_webhook_chaos_active(self) -> bool:
        """Check whether simulated webhook outage is enabled."""
        redis_client = get_redis()
        flag = redis_client.get(CHAOS_WEBHOOK_KEY)
        if flag is not None:
            return flag == "1"
        return self.simulate_webhook_outage

    def get_dlq_depth(self) -> int:
        """Return current number of failed alert events waiting in Redis DLQ."""
        redis_client = get_redis()
        depth = int(redis_client.llen(DLQ_REDIS_KEY))
        FX_DLQ_DEPTH.set(depth)
        return depth

    def get_dlq_items(self) -> list[dict[str, Any]]:
        """Inspect all payloads currently stored in the Redis Dead-Letter Queue."""
        redis_client = get_redis()
        raw_items = redis_client.lrange(DLQ_REDIS_KEY, 0, -1)
        items = [json.loads(item) for item in raw_items]
        FX_DLQ_DEPTH.set(len(items))
        return items

    def _deliver_webhook(self, webhook_url: str, payload: dict[str, Any]) -> None:
        """Send alert notification payload or raise error when webhook outage is active."""
        if self.is_webhook_chaos_active():
            raise ConnectionError("Simulated downstream webhook receiver HTTP 502 Bad Gateway")

        # Internal sink shortcut so local/test runs don't require a separate HTTP process
        if "/api/v1/internal/webhook-sink" in webhook_url:
            return

        with httpx.Client(timeout=3.0) as client:
            resp = client.post(webhook_url, json=payload)
            resp.raise_for_status()

    def trigger_alert(
        self,
        db: Session,
        rule_id: int | None,
        rule_type: str,
        message: str,
        current_value: float,
        threshold_value: float,
        webhook_url: str,
    ) -> AlertEvent:
        """Create an AlertEvent, attempt webhook delivery, or push to Redis DLQ on failure."""
        redis_client = get_redis()
        event = AlertEvent(
            rule_id=rule_id,
            rule_type=rule_type,
            message=message,
            current_value=current_value,
            threshold_value=threshold_value,
            status="SENT",
        )
        db.add(event)
        db.flush()

        payload = {
            "event_id": event.id,
            "rule_id": rule_id,
            "rule_type": rule_type,
            "message": message,
            "current_value": current_value,
            "threshold_value": threshold_value,
            "webhook_url": webhook_url,
            "created_at": datetime.now(UTC).isoformat(),
        }

        try:
            self._deliver_webhook(webhook_url, payload)
            event.status = "SENT"
            event.error_detail = None
            FX_ALERTS_TRIGGERED_TOTAL.labels(rule_type=rule_type, status="SENT").inc()
        except Exception as exc:
            event.status = "FAILED_DLQ"
            event.error_detail = str(exc)
            redis_client.rpush(DLQ_REDIS_KEY, json.dumps(payload))
            FX_ALERTS_TRIGGERED_TOTAL.labels(rule_type=rule_type, status="FAILED_DLQ").inc()
            logger.error(
                "Alert delivery failed (event_id=%s); routed to Redis DLQ: %s",
                event.id,
                exc,
            )

        db.commit()
        db.refresh(event)
        self.get_dlq_depth()
        return event

    def evaluate_all_rules(self, db: Session) -> list[AlertEvent]:
        """Evaluate active FX rate rules and budget threshold rules."""
        triggered: list[AlertEvent] = []
        active_rules = db.query(AlertRule).filter(AlertRule.is_active.is_(True)).all()

        for rule in active_rules:
            if rule.rule_type in ("FX_RATE_ABOVE", "FX_RATE_BELOW"):
                rate, stale = fx_service.get_conversion_rate(
                    db,
                    rule.base_currency,
                    rule.target_currency,
                )
                should_fire = (rule.rule_type == "FX_RATE_ABOVE" and rate >= rule.threshold_value) or (
                    rule.rule_type == "FX_RATE_BELOW" and rate <= rule.threshold_value
                )

                if should_fire:
                    msg = (
                        f"[{rule.name}] {rule.base_currency}/{rule.target_currency} rate {rate:.2f} "
                        f"crossed threshold {rule.threshold_value:.2f} (stale={stale})"
                    )
                    ev = self.trigger_alert(
                        db=db,
                        rule_id=rule.id,
                        rule_type=rule.rule_type,
                        message=msg,
                        current_value=rate,
                        threshold_value=rule.threshold_value,
                        webhook_url=rule.webhook_url,
                    )
                    triggered.append(ev)

            elif rule.rule_type == "BUDGET_THRESHOLD":
                budgets = db.query(Budget).all()
                for budget in budgets:
                    summary = compute_budget_summary(budget)
                    if summary.utilization_pct >= rule.threshold_value:
                        msg = (
                            f"[{rule.name}] Budget '{budget.name}' utilization at "
                            f"{summary.utilization_pct:.1f}% (threshold: {rule.threshold_value:.1f}%)"
                        )
                        ev = self.trigger_alert(
                            db=db,
                            rule_id=rule.id,
                            rule_type=rule.rule_type,
                            message=msg,
                            current_value=summary.utilization_pct,
                            threshold_value=rule.threshold_value,
                            webhook_url=rule.webhook_url,
                        )
                        triggered.append(ev)

        return triggered

    def replay_dlq(self, db: Session, max_items: int = 50) -> dict[str, Any]:
        """Drain failed alerts from Redis DLQ and retry delivery (Self-Healing Recovery Flow)."""
        redis_client = get_redis()
        processed = 0
        replayed_ids: list[int] = []
        requeued = 0

        for _ in range(max_items):
            raw = redis_client.lpop(DLQ_REDIS_KEY)
            if not raw:
                break
            processed += 1
            item = json.loads(raw)
            event_id = int(item["event_id"])
            webhook_url = item.get(
                "webhook_url",
                "http://localhost:8000/api/v1/internal/webhook-sink",
            )

            try:
                self._deliver_webhook(webhook_url, item)
                db_event = db.query(AlertEvent).filter(AlertEvent.id == event_id).first()
                if db_event:
                    db_event.status = "REPLAYED"
                    db_event.error_detail = None
                    db_event.replayed_at = datetime.now(UTC)
                    db.commit()
                replayed_ids.append(event_id)
                FX_ALERTS_TRIGGERED_TOTAL.labels(
                    rule_type=item.get("rule_type", "UNKNOWN"),
                    status="REPLAYED",
                ).inc()
            except Exception as exc:
                # Push back to tail of DLQ if downstream is still unhealthy
                redis_client.rpush(DLQ_REDIS_KEY, raw)
                requeued += 1
                logger.warning("DLQ replay attempt failed for event_id=%d: %s", event_id, exc)

        remaining_depth = self.get_dlq_depth()
        return {
            "processed": processed,
            "replayed_count": len(replayed_ids),
            "replayed_event_ids": replayed_ids,
            "requeued_count": requeued,
            "remaining_dlq_depth": remaining_depth,
        }


alerting_service = AlertingService()
