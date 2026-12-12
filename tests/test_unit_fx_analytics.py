"""Unit tests for Circuit Breaker state transitions, FX fallback resolution, and Volatility Analytics."""

import time
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Budget, ExchangeRate, Expense
from app.services.analytics import compute_budget_summary, compute_volatility_stats
from app.services.fx_provider import CircuitBreaker, fx_service


def test_circuit_breaker_lifecycle() -> None:
    """Verify CLOSED -> OPEN -> HALF_OPEN -> CLOSED state machine transitions."""
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=0.05)
    assert cb.state == "CLOSED"
    assert cb.allow_request() is True

    cb.record_failure()
    cb.record_failure()
    assert cb.state == "CLOSED"

    # Third failure trips the breaker to OPEN
    cb.record_failure()
    assert cb.state == "OPEN"
    assert cb.allow_request() is False

    # Wait for recovery timeout to transition into HALF_OPEN
    time.sleep(0.06)
    assert cb.allow_request() is True
    assert cb.state == "HALF_OPEN"

    # Successful probe closes the breaker
    cb.record_success()
    assert cb.state == "CLOSED"
    assert cb.failure_count == 0


def test_volatility_stats_calculation(db_session: Session) -> None:
    """Verify moving average, standard deviation, and upward trend detection."""
    now = datetime.now(UTC)
    sample_rates = [400.0, 402.0, 405.0, 408.0, 412.0]
    for i, val in enumerate(sample_rates):
        db_session.add(
            ExchangeRate(
                base_currency="EUR",
                target_currency="HUF",
                rate=val,
                source="unit-test",
                fetched_at=now - timedelta(hours=len(sample_rates) - i),
            )
        )
    db_session.commit()

    stats = compute_volatility_stats(db_session, base_currency="EUR", target_currency="HUF")
    assert stats.sample_count == 5
    assert stats.latest_rate == 412.0
    assert stats.min_rate == 400.0
    assert stats.max_rate == 412.0
    assert stats.mean_rate == 405.4
    assert stats.std_dev > 4.0
    assert stats.trend == "UPWARD"


def test_budget_utilization_summary(db_session: Session) -> None:
    """Verify budget summary aggregation, threshold detection, and remaining calculation."""
    budget = Budget(
        name="DevSecOps Tooling",
        base_currency="HUF",
        monthly_limit=100000.0,
        alert_threshold_pct=80.0,
    )
    db_session.add(budget)
    db_session.commit()
    db_session.refresh(budget)

    db_session.add(
        Expense(
            budget_id=budget.id,
            description="Container Registry Subscription",
            category="secops",
            original_amount=210.0,
            original_currency="EUR",
            applied_rate=400.0,
            converted_amount=84000.0,
            rate_was_stale=False,
        )
    )
    db_session.commit()
    db_session.refresh(budget)

    summary = compute_budget_summary(budget)
    assert summary.total_spent == 84000.0
    assert summary.utilization_pct == 84.0
    assert summary.remaining_budget == 16000.0
    assert summary.is_over_threshold is True
    assert summary.is_exceeded is False


def test_fx_fallback_when_chaos_outage_active(db_session: Session) -> None:
    """Verify that upstream FX outage uses LKG / DB fallback without crashing expense conversion."""
    db_session.add(
        ExchangeRate(
            base_currency="EUR",
            target_currency="HUF",
            rate=411.25,
            source="seeded-db",
        )
    )
    db_session.commit()

    fx_service.set_chaos_outage(True)
    sync_result = fx_service.sync_rates(db_session, base="EUR")
    assert sync_result["stale"] is True
    assert sync_result["rates"]["HUF"] == 411.25

    rate, stale = fx_service.get_conversion_rate(db_session, "EUR", "HUF")
    assert rate == 411.25
    assert stale is True
