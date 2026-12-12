"""Volatility, moving average, and multi-currency budget exposure analytics engine."""

import math

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models import Budget, ExchangeRate
from app.observability import FX_BUDGET_UTILIZATION_RATIO
from app.schemas import BudgetSummary, VolatilityStats


def compute_budget_summary(budget: Budget) -> BudgetSummary:
    """Aggregate multi-currency expenses into the budget's base currency and update SLI gauges."""
    total_spent = round(sum(exp.converted_amount for exp in budget.expenses), 2)
    utilization_pct = round((total_spent / budget.monthly_limit) * 100.0, 2) if budget.monthly_limit > 0 else 0.0
    remaining = round(max(0.0, budget.monthly_limit - total_spent), 2)
    is_over_threshold = utilization_pct >= budget.alert_threshold_pct
    is_exceeded = total_spent > budget.monthly_limit

    FX_BUDGET_UTILIZATION_RATIO.labels(
        budget_id=str(budget.id),
        budget_name=budget.name,
        currency=budget.base_currency,
    ).set(round(utilization_pct / 100.0, 4))

    return BudgetSummary(
        id=budget.id,
        name=budget.name,
        base_currency=budget.base_currency,
        monthly_limit=budget.monthly_limit,
        alert_threshold_pct=budget.alert_threshold_pct,
        total_spent=total_spent,
        utilization_pct=utilization_pct,
        remaining_budget=remaining,
        is_over_threshold=is_over_threshold,
        is_exceeded=is_exceeded,
        expense_count=len(budget.expenses),
        created_at=budget.created_at,
    )


def compute_volatility_stats(
    db: Session,
    base_currency: str = "EUR",
    target_currency: str = "HUF",
    window_size: int = 30,
) -> VolatilityStats:
    """Compute moving average, standard deviation, min/max range, and trend direction for an FX pair."""
    base = base_currency.upper()
    target = target_currency.upper()

    rows = (
        db.query(ExchangeRate)
        .filter(
            ExchangeRate.base_currency == base,
            ExchangeRate.target_currency == target,
        )
        .order_by(desc(ExchangeRate.fetched_at), desc(ExchangeRate.id))
        .limit(window_size)
        .all()
    )

    if not rows:
        return VolatilityStats(
            base_currency=base,
            target_currency=target,
            sample_count=0,
            latest_rate=0.0,
            mean_rate=0.0,
            min_rate=0.0,
            max_rate=0.0,
            std_dev=0.0,
            volatility_pct=0.0,
            trend="STABLE",
        )

    values = [r.rate for r in rows]
    sample_count = len(values)
    latest_rate = values[0]
    oldest_rate = values[-1]
    mean_rate = sum(values) / sample_count
    min_rate = min(values)
    max_rate = max(values)

    if sample_count > 1:
        variance = sum((x - mean_rate) ** 2 for x in values) / (sample_count - 1)
        std_dev = math.sqrt(variance)
    else:
        std_dev = 0.0

    volatility_pct = (std_dev / mean_rate) * 100.0 if mean_rate > 0 else 0.0

    delta_pct = ((latest_rate - oldest_rate) / oldest_rate) * 100.0 if oldest_rate > 0 else 0.0
    if delta_pct > 0.35:
        trend = "UPWARD"
    elif delta_pct < -0.35:
        trend = "DOWNWARD"
    else:
        trend = "STABLE"

    return VolatilityStats(
        base_currency=base,
        target_currency=target,
        sample_count=sample_count,
        latest_rate=round(latest_rate, 4),
        mean_rate=round(mean_rate, 4),
        min_rate=round(min_rate, 4),
        max_rate=round(max_rate, 4),
        std_dev=round(std_dev, 4),
        volatility_pct=round(volatility_pct, 4),
        trend=trend,
    )
