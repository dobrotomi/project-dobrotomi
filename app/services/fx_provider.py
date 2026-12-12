"""External Exchange Rate integration with Circuit Breaker, Redis LKG Cache, and DB Fallback."""

import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_redis
from app.models import ExchangeRate
from app.observability import FX_CIRCUIT_BREAKER_STATE, FX_RATE_GAUGE, FX_SYNC_TOTAL

logger = logging.getLogger(__name__)

# Baseline reference rates relative to EUR (used only for cold-start bootstrap if offline)
BASELINE_EUR_RATES: dict[str, float] = {
    "EUR": 1.0,
    "HUF": 408.50,
    "USD": 1.055,
    "GBP": 0.835,
    "CHF": 0.935,
}


class CircuitBreaker:
    """State machine managing external FX API resiliency (CLOSED -> OPEN -> HALF_OPEN)."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time: float = 0.0
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
        FX_CIRCUIT_BREAKER_STATE.set(0)

    def allow_request(self) -> bool:
        """Check whether an outbound call is allowed under current breaker state."""
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                FX_CIRCUIT_BREAKER_STATE.set(2)
                logger.info("Circuit Breaker transitioned OPEN -> HALF_OPEN after %.1fs", elapsed)
                return True
            return False
        # HALF_OPEN allows a probe request
        return True

    def record_success(self) -> None:
        """Reset failure counters and close the circuit."""
        self.failure_count = 0
        self.state = "CLOSED"
        FX_CIRCUIT_BREAKER_STATE.set(0)

    def record_failure(self) -> None:
        """Increment failure count and trip circuit to OPEN if threshold reached."""
        self.failure_count += 1
        self.last_failure_time = time.monotonic()
        if self.failure_count >= self.failure_threshold or self.state == "HALF_OPEN":
            self.state = "OPEN"
            FX_CIRCUIT_BREAKER_STATE.set(1)
            logger.warning(
                "Circuit Breaker tripped to OPEN (failures=%d, threshold=%d)",
                self.failure_count,
                self.failure_threshold,
            )

    def force_reset(self) -> None:
        """Explicitly close circuit breaker (used by recovery runbook / admin endpoint)."""
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = "CLOSED"
        FX_CIRCUIT_BREAKER_STATE.set(0)


class FxProviderService:
    """Fetches, caches, and converts multi-currency exchange rates with graceful degradation."""

    def __init__(self) -> None:
        self.breaker = CircuitBreaker(
            failure_threshold=settings.fx_cb_failure_threshold,
            recovery_timeout=float(settings.fx_cb_recovery_timeout_seconds),
        )
        self.simulate_fx_outage: bool = False

    def set_chaos_outage(self, enabled: bool) -> None:
        """Enable or disable simulated upstream FX provider failure."""
        self.simulate_fx_outage = enabled
        redis_client = get_redis()
        redis_client.set("fxguard:chaos:fx_outage", "1" if enabled else "0")
        logger.warning("Chaos FX Outage simulation set to: %s", enabled)

    def is_chaos_outage_active(self) -> bool:
        """Check whether simulated upstream FX outage is active."""
        redis_client = get_redis()
        flag = redis_client.get("fxguard:chaos:fx_outage")
        if flag is not None:
            return flag == "1"
        return self.simulate_fx_outage

    def fetch_external_rates(self, base: str = "EUR") -> dict[str, float]:
        """Perform HTTP GET to Frankfurter ECB API or raise error if outage/circuit is open."""
        if not self.breaker.allow_request():
            raise RuntimeError("Circuit breaker is OPEN; fast-failing external FX request")

        if self.is_chaos_outage_active():
            self.breaker.record_failure()
            raise ConnectionError("Simulated upstream FX API timeout / HTTP 503 (Chaos Mode active)")

        targets = [c for c in settings.supported_currencies_list if c != base]
        url = f"{settings.fx_provider_url}/latest"
        params = {"from": base, "to": ",".join(targets)}

        try:
            with httpx.Client(timeout=4.0) as client:
                response = client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
                rates: dict[str, float] = {base: 1.0}
                for cur, val in payload.get("rates", {}).items():
                    rates[cur.upper()] = float(val)
                self.breaker.record_success()
                return rates
        except Exception as exc:
            self.breaker.record_failure()
            raise RuntimeError(f"Upstream FX API call failed: {exc}") from exc

    def sync_rates(self, db: Session, base: str = "EUR") -> dict[str, Any]:
        """Synchronize latest FX rates into Redis cache and PostgreSQL history with fallback."""
        base = base.upper()
        redis_client = get_redis()
        now = datetime.now(UTC)

        try:
            rates = self.fetch_external_rates(base=base)
            for target, rate_val in rates.items():
                record = ExchangeRate(
                    base_currency=base,
                    target_currency=target,
                    rate=rate_val,
                    source="ecb-frankfurter",
                    fetched_at=now,
                )
                db.add(record)
                FX_RATE_GAUGE.labels(base_currency=base, target_currency=target).set(rate_val)

            db.commit()
            cache_payload = {
                "base": base,
                "rates": rates,
                "source": "ecb-frankfurter",
                "fetched_at": now.isoformat(),
            }
            redis_client.setex(
                f"fxguard:rates:{base}",
                settings.fx_cache_ttl_seconds,
                json.dumps(cache_payload),
            )
            # Also store a long-lived Last-Known-Good (LKG) snapshot in Redis for resilience
            redis_client.set(f"fxguard:rates:lkg:{base}", json.dumps(cache_payload))
            FX_SYNC_TOTAL.labels(outcome="success").inc()

            return {
                "base": base,
                "rates": rates,
                "source": "ecb-frankfurter",
                "stale": False,
                "circuit_breaker": self.breaker.state,
                "fetched_at": now,
            }
        except Exception as exc:
            logger.warning("FX sync degraded (%s). Activating LKG / DB fallback.", exc)
            FX_SYNC_TOTAL.labels(outcome="fallback").inc()
            return self._resolve_fallback_rates(db, base=base)

    def _resolve_fallback_rates(self, db: Session, base: str = "EUR") -> dict[str, Any]:
        """Retrieve Last-Known-Good (LKG) rates from Redis or PostgreSQL when upstream fails."""
        redis_client = get_redis()
        lkg_raw = redis_client.get(f"fxguard:rates:lkg:{base}")
        if lkg_raw:
            parsed = json.loads(lkg_raw)
            return {
                "base": base,
                "rates": parsed["rates"],
                "source": "redis-lkg-fallback",
                "stale": True,
                "circuit_breaker": self.breaker.state,
                "fetched_at": datetime.fromisoformat(parsed["fetched_at"]),
            }

        # Fallback to latest database records
        db_rates: dict[str, float] = {base: 1.0}
        latest_fetched = datetime.now(UTC)
        for currency in settings.supported_currencies_list:
            if currency == base:
                continue
            row = (
                db.query(ExchangeRate)
                .filter(
                    ExchangeRate.base_currency == base,
                    ExchangeRate.target_currency == currency,
                )
                .order_by(desc(ExchangeRate.fetched_at))
                .first()
            )
            if row:
                db_rates[currency] = row.rate
                latest_fetched = row.fetched_at

        if len(db_rates) > 1:
            return {
                "base": base,
                "rates": db_rates,
                "source": "postgresql-lkg-fallback",
                "stale": True,
                "circuit_breaker": self.breaker.state,
                "fetched_at": latest_fetched,
            }

        # Ultimate cold-start baseline fallback
        return {
            "base": "EUR",
            "rates": dict(BASELINE_EUR_RATES),
            "source": "static-baseline-fallback",
            "stale": True,
            "circuit_breaker": self.breaker.state,
            "fetched_at": latest_fetched,
        }

    def get_conversion_rate(
        self,
        db: Session,
        from_currency: str,
        to_currency: str,
    ) -> tuple[float, bool]:
        """Calculate conversion multiplier from `from_currency` to `to_currency` and stale flag."""
        from_cur = from_currency.upper()
        to_cur = to_currency.upper()
        if from_cur == to_cur:
            return 1.0, False

        redis_client = get_redis()
        cached_raw = redis_client.get("fxguard:rates:EUR")
        stale = False

        if cached_raw and not self.is_chaos_outage_active() and self.breaker.state == "CLOSED":
            data = json.loads(cached_raw)
            rates = data["rates"]
        else:
            sync_result = self.sync_rates(db, base="EUR")
            rates = sync_result["rates"]
            stale = bool(sync_result["stale"])

        rate_from = float(rates.get(from_cur, BASELINE_EUR_RATES.get(from_cur, 1.0)))
        rate_to = float(rates.get(to_cur, BASELINE_EUR_RATES.get(to_cur, 1.0)))

        cross_rate = round(rate_to / rate_from, 6)
        return cross_rate, stale


fx_service = FxProviderService()
