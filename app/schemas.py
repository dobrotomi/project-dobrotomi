"""Pydantic schemas for request validation and response serialization."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BudgetCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120, examples=["Cloud & SaaS Operations 2026"])
    base_currency: str = Field(default="HUF", min_length=3, max_length=3)
    monthly_limit: float = Field(..., gt=0, examples=[500000.0])
    alert_threshold_pct: float = Field(default=80.0, gt=0, le=100.0)


class BudgetSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    base_currency: str
    monthly_limit: float
    alert_threshold_pct: float
    total_spent: float
    utilization_pct: float
    remaining_budget: float
    is_over_threshold: bool
    is_exceeded: bool
    expense_count: int
    created_at: datetime


class ExpenseCreate(BaseModel):
    budget_id: int = Field(..., gt=0)
    description: str = Field(..., min_length=2, max_length=255, examples=["AWS EKS Cluster Node Group"])
    category: str = Field(default="cloud-infra", max_length=80)
    original_amount: float = Field(..., gt=0, examples=[350.0])
    original_currency: str = Field(default="EUR", min_length=3, max_length=3)


class ExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    budget_id: int
    description: str
    category: str
    original_amount: float
    original_currency: str
    applied_rate: float
    converted_amount: float
    rate_was_stale: bool
    created_at: datetime


class ExchangeRatePoint(BaseModel):
    base_currency: str
    target_currency: str
    rate: float
    source: str
    stale: bool = False
    fetched_at: datetime


class VolatilityStats(BaseModel):
    base_currency: str
    target_currency: str
    sample_count: int
    latest_rate: float
    mean_rate: float
    min_rate: float
    max_rate: float
    std_dev: float
    volatility_pct: float
    trend: str


class AlertRuleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120, examples=["EUR/HUF High Volatility Guard"])
    rule_type: str = Field(
        default="FX_RATE_ABOVE",
        pattern="^(FX_RATE_ABOVE|FX_RATE_BELOW|BUDGET_THRESHOLD)$",
    )
    base_currency: str = Field(default="EUR", min_length=3, max_length=3)
    target_currency: str = Field(default="HUF", min_length=3, max_length=3)
    threshold_value: float = Field(..., gt=0, examples=[405.0])
    webhook_url: str = Field(default="http://localhost:8000/api/v1/internal/webhook-sink")


class AlertRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    rule_type: str
    base_currency: str
    target_currency: str
    threshold_value: float
    webhook_url: str
    is_active: bool
    created_at: datetime


class AlertEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_id: int | None
    rule_type: str
    message: str
    current_value: float
    threshold_value: float
    status: str
    error_detail: str | None
    created_at: datetime
    replayed_at: datetime | None


class ChaosConfigRequest(BaseModel):
    simulate_fx_outage: bool = Field(
        default=False,
        description="When True, external FX provider calls fail to test Circuit Breaker & LKG fallback.",
    )
    simulate_webhook_outage: bool = Field(
        default=False,
        description="When True, outbound alert webhook deliveries fail and route into Redis DLQ.",
    )
