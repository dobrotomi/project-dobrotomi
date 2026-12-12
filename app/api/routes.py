"""REST API endpoints for Budgets, Multi-currency Expenses, FX Rates, Volatility, Alerts & Chaos Recovery."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, get_redis
from app.models import AlertEvent, AlertRule, Budget, ExchangeRate, Expense
from app.schemas import (
    AlertEventResponse,
    AlertRuleCreate,
    AlertRuleResponse,
    BudgetCreate,
    BudgetSummary,
    ChaosConfigRequest,
    ExpenseCreate,
    ExpenseResponse,
    VolatilityStats,
)
from app.services.alerting import alerting_service
from app.services.analytics import compute_budget_summary, compute_volatility_stats
from app.services.fx_provider import BASELINE_EUR_RATES, fx_service

router = APIRouter()


@router.get("/health/live", tags=["Health & Readiness"])
def liveness_probe() -> dict[str, str]:
    """Kubernetes liveness probe endpoint."""
    return {"status": "alive", "service": settings.app_name, "version": settings.app_version}


@router.get("/health/ready", tags=["Health & Readiness"])
def readiness_probe(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Kubernetes readiness probe verifying PostgreSQL and Redis connectivity."""
    db.execute(text("SELECT 1"))
    redis_client = get_redis()
    redis_ok = bool(redis_client.ping())
    return {
        "status": "ready",
        "database": "connected",
        "redis": "connected" if redis_ok else "fallback",
        "circuit_breaker": fx_service.breaker.state,
        "dlq_depth": alerting_service.get_dlq_depth(),
    }


# ---------------------------------------------------------------------------
# User Flow 1: Multi-Currency Budgets & Expenses
# ---------------------------------------------------------------------------


@router.post(
    "/api/v1/budgets",
    response_model=BudgetSummary,
    status_code=status.HTTP_201_CREATED,
    tags=["Budgets & Expenses"],
)
def create_budget(payload: BudgetCreate, db: Session = Depends(get_db)) -> BudgetSummary:
    """Create a cost center budget in a base currency (e.g., HUF or EUR)."""
    existing = db.query(Budget).filter(Budget.name == payload.name).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Budget with name '{payload.name}' already exists.",
        )
    budget = Budget(
        name=payload.name,
        base_currency=payload.base_currency.upper(),
        monthly_limit=payload.monthly_limit,
        alert_threshold_pct=payload.alert_threshold_pct,
    )
    db.add(budget)
    db.commit()
    db.refresh(budget)
    return compute_budget_summary(budget)


@router.get("/api/v1/budgets", response_model=list[BudgetSummary], tags=["Budgets & Expenses"])
def list_budgets(db: Session = Depends(get_db)) -> list[BudgetSummary]:
    """List all budgets with real-time converted utilization metrics."""
    budgets = db.query(Budget).order_by(Budget.id).all()
    return [compute_budget_summary(b) for b in budgets]


@router.get("/api/v1/budgets/{budget_id}", response_model=BudgetSummary, tags=["Budgets & Expenses"])
def get_budget(budget_id: int, db: Session = Depends(get_db)) -> BudgetSummary:
    """Retrieve a specific budget summary by ID."""
    budget = db.query(Budget).filter(Budget.id == budget_id).first()
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    return compute_budget_summary(budget)


@router.post(
    "/api/v1/expenses",
    response_model=ExpenseResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Budgets & Expenses"],
)
def create_expense(payload: ExpenseCreate, db: Session = Depends(get_db)) -> Expense:
    """Record an expense in any supported currency, automatically converting to the budget base currency."""
    budget = db.query(Budget).filter(Budget.id == payload.budget_id).first()
    if not budget:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target budget not found")

    orig_cur = payload.original_currency.upper()
    rate, stale = fx_service.get_conversion_rate(
        db=db,
        from_currency=orig_cur,
        to_currency=budget.base_currency,
    )
    converted = round(payload.original_amount * rate, 2)

    expense = Expense(
        budget_id=budget.id,
        description=payload.description,
        category=payload.category,
        original_amount=payload.original_amount,
        original_currency=orig_cur,
        applied_rate=rate,
        converted_amount=converted,
        rate_was_stale=stale,
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)
    db.refresh(budget)

    summary = compute_budget_summary(budget)
    if summary.is_over_threshold:
        alerting_service.trigger_alert(
            db=db,
            rule_id=None,
            rule_type="BUDGET_THRESHOLD",
            message=(
                f"Budget '{budget.name}' reached {summary.utilization_pct:.1f}% "
                f"({summary.total_spent:.2f} / {budget.monthly_limit:.2f} {budget.base_currency})"
            ),
            current_value=summary.utilization_pct,
            threshold_value=budget.alert_threshold_pct,
            webhook_url=settings.alert_webhook_url,
        )

    return expense


@router.get("/api/v1/expenses", response_model=list[ExpenseResponse], tags=["Budgets & Expenses"])
def list_expenses(
    budget_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Expense]:
    """List recorded multi-currency expenses."""
    query = db.query(Expense)
    if budget_id is not None:
        query = query.filter(Expense.budget_id == budget_id)
    return query.order_by(desc(Expense.created_at), desc(Expense.id)).limit(100).all()


# ---------------------------------------------------------------------------
# User Flow 2: Exchange Rate Sync, Volatility Analytics & Alert Rules
# ---------------------------------------------------------------------------


@router.post("/api/v1/rates/sync", tags=["FX Rates & Volatility"])
def sync_exchange_rates(
    evaluate_alerts: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Synchronize exchange rates from ECB/Frankfurter (or fallback on outage) and evaluate alert rules."""
    result = fx_service.sync_rates(db, base="EUR")
    triggered_events: list[AlertEvent] = []
    if evaluate_alerts:
        triggered_events = alerting_service.evaluate_all_rules(db)
    return {
        "sync": result,
        "alerts_triggered": len(triggered_events),
        "dlq_depth": alerting_service.get_dlq_depth(),
    }


@router.get("/api/v1/rates/latest", tags=["FX Rates & Volatility"])
def get_latest_rates(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return latest known FX rates and circuit breaker status."""
    result = fx_service._resolve_fallback_rates(db, base="EUR")
    result["circuit_breaker"] = fx_service.breaker.state
    result["chaos_fx_outage"] = fx_service.is_chaos_outage_active()
    return result


@router.get(
    "/api/v1/rates/volatility",
    response_model=VolatilityStats,
    tags=["FX Rates & Volatility"],
)
def get_rate_volatility(
    base_currency: str = Query(default="EUR"),
    target_currency: str = Query(default="HUF"),
    window_size: int = Query(default=30, ge=2, le=365),
    db: Session = Depends(get_db),
) -> VolatilityStats:
    """Compute moving average, standard deviation, and trend for a currency pair."""
    return compute_volatility_stats(
        db=db,
        base_currency=base_currency,
        target_currency=target_currency,
        window_size=window_size,
    )


@router.post(
    "/api/v1/alerts/rules",
    response_model=AlertRuleResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Alerting & DLQ"],
)
def create_alert_rule(payload: AlertRuleCreate, db: Session = Depends(get_db)) -> AlertRule:
    """Create a threshold alerting rule for FX rate movements or budget utilization."""
    rule = AlertRule(
        name=payload.name,
        rule_type=payload.rule_type,
        base_currency=payload.base_currency.upper(),
        target_currency=payload.target_currency.upper(),
        threshold_value=payload.threshold_value,
        webhook_url=payload.webhook_url,
        is_active=True,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.get(
    "/api/v1/alerts/rules",
    response_model=list[AlertRuleResponse],
    tags=["Alerting & DLQ"],
)
def list_alert_rules(db: Session = Depends(get_db)) -> list[AlertRule]:
    """List all configured alert rules."""
    return db.query(AlertRule).order_by(AlertRule.id).all()


@router.get(
    "/api/v1/alerts/events",
    response_model=list[AlertEventResponse],
    tags=["Alerting & DLQ"],
)
def list_alert_events(db: Session = Depends(get_db)) -> list[AlertEvent]:
    """List recent alert events including SENT, FAILED_DLQ, and REPLAYED statuses."""
    return db.query(AlertEvent).order_by(desc(AlertEvent.id)).limit(50).all()


# ---------------------------------------------------------------------------
# User Flow 3: Fault Injection (Chaos) & Self-Healing Recovery (DLQ Replay)
# ---------------------------------------------------------------------------


@router.post("/api/v1/admin/chaos", tags=["Chaos & Recovery"])
def configure_chaos_mode(payload: ChaosConfigRequest) -> dict[str, Any]:
    """Enable or disable upstream FX outage and webhook outage for resiliency & recovery testing."""
    fx_service.set_chaos_outage(payload.simulate_fx_outage)
    alerting_service.set_webhook_chaos(payload.simulate_webhook_outage)
    if not payload.simulate_fx_outage:
        fx_service.breaker.force_reset()

    return {
        "simulate_fx_outage": fx_service.is_chaos_outage_active(),
        "simulate_webhook_outage": alerting_service.is_webhook_chaos_active(),
        "circuit_breaker_state": fx_service.breaker.state,
        "dlq_depth": alerting_service.get_dlq_depth(),
    }


@router.get("/api/v1/admin/dlq", tags=["Chaos & Recovery"])
def inspect_dlq() -> dict[str, Any]:
    """Inspect failed alert messages currently queued in the Redis Dead-Letter Queue."""
    items = alerting_service.get_dlq_items()
    return {"dlq_depth": len(items), "items": items}


@router.post("/api/v1/admin/dlq/replay", tags=["Chaos & Recovery"])
def replay_dead_letter_queue(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Drain and re-deliver failed alert notifications from the Redis Dead-Letter Queue."""
    return alerting_service.replay_dlq(db=db)


@router.post("/api/v1/internal/webhook-sink", tags=["Internal"])
def internal_webhook_sink(payload: dict[str, Any]) -> dict[str, Any]:
    """Built-in webhook receiver sink for local verification of alert deliveries."""
    return {"received": True, "event_id": payload.get("event_id")}


@router.post("/api/v1/admin/seed", tags=["Chaos & Recovery"])
def seed_demo_data(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Populate realistic multi-currency historical FX series, budgets, expenses, and alert rules."""
    now = datetime.now(UTC)
    existing_rates = db.query(ExchangeRate).count()
    if existing_rates < 10:
        # Seed 14 days of realistic historical observations for volatility calculation
        huf_series = [404.2, 405.1, 406.8, 405.9, 407.4, 408.9, 409.5, 408.1, 410.2, 411.0, 409.8, 408.5]
        usd_series = [1.082, 1.079, 1.075, 1.071, 1.068, 1.064, 1.060, 1.058, 1.054, 1.051, 1.053, 1.055]
        for idx, (huf_val, usd_val) in enumerate(zip(huf_series, usd_series, strict=False)):
            ts = now - timedelta(days=len(huf_series) - idx)
            db.add(
                ExchangeRate(
                    base_currency="EUR",
                    target_currency="HUF",
                    rate=huf_val,
                    source="ecb-historical-seed",
                    fetched_at=ts,
                )
            )
            db.add(
                ExchangeRate(
                    base_currency="EUR",
                    target_currency="USD",
                    rate=usd_val,
                    source="ecb-historical-seed",
                    fetched_at=ts,
                )
            )
            db.add(
                ExchangeRate(
                    base_currency="EUR",
                    target_currency="GBP",
                    rate=BASELINE_EUR_RATES["GBP"],
                    source="ecb-historical-seed",
                    fetched_at=ts,
                )
            )
        db.commit()

    redis_client = get_redis()
    lkg_payload = {
        "base": "EUR",
        "rates": BASELINE_EUR_RATES,
        "source": "ecb-seed",
        "fetched_at": now.isoformat(),
    }
    import json

    redis_client.set("fxguard:rates:lkg:EUR", json.dumps(lkg_payload))
    redis_client.setex("fxguard:rates:EUR", settings.fx_cache_ttl_seconds, json.dumps(lkg_payload))

    budget = db.query(Budget).filter(Budget.name == "Cloud & DevOps Platform Q4").first()
    if not budget:
        budget = Budget(
            name="Cloud & DevOps Platform Q4",
            base_currency="HUF",
            monthly_limit=500000.0,
            alert_threshold_pct=80.0,
        )
        db.add(budget)
        db.commit()
        db.refresh(budget)

        db.add(
            Expense(
                budget_id=budget.id,
                description="Managed Kubernetes Control Plane (EUR)",
                category="cloud-infra",
                original_amount=450.0,
                original_currency="EUR",
                applied_rate=408.5,
                converted_amount=round(450.0 * 408.5, 2),
                rate_was_stale=False,
            )
        )
        db.add(
            Expense(
                budget_id=budget.id,
                description="GitHub Actions & Security Scanner Runners (USD)",
                category="ci-cd",
                original_amount=320.0,
                original_currency="USD",
                applied_rate=round(408.5 / 1.055, 4),
                converted_amount=round(320.0 * (408.5 / 1.055), 2),
                rate_was_stale=False,
            )
        )
        db.commit()

    rule = db.query(AlertRule).filter(AlertRule.name == "EUR/HUF Volatility Threshold (>405)").first()
    if not rule:
        rule = AlertRule(
            name="EUR/HUF Volatility Threshold (>405)",
            rule_type="FX_RATE_ABOVE",
            base_currency="EUR",
            target_currency="HUF",
            threshold_value=405.0,
            webhook_url=settings.alert_webhook_url,
            is_active=True,
        )
        db.add(rule)
        db.commit()

    return {
        "seeded": True,
        "budgets_count": db.query(Budget).count(),
        "expenses_count": db.query(Expense).count(),
        "exchange_rates_count": db.query(ExchangeRate).count(),
        "alert_rules_count": db.query(AlertRule).count(),
    }
