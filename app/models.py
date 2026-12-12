"""Persistent database models for Budgets, Multi-currency Expenses, Exchange Rates, and Alerts."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Budget(Base):
    """Cost center or project budget defined in a base currency (e.g., HUF or EUR)."""

    __tablename__ = "budgets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    base_currency: Mapped[str] = mapped_column(String(10), nullable=False, default="HUF")
    monthly_limit: Mapped[float] = mapped_column(Float, nullable=False)
    alert_threshold_pct: Mapped[float] = mapped_column(Float, nullable=False, default=80.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    expenses: Mapped[list["Expense"]] = relationship(
        "Expense",
        back_populates="budget",
        cascade="all, delete-orphan",
    )


class Expense(Base):
    """Multi-currency expense item converted to the budget's base currency using active FX rate."""

    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    budget_id: Mapped[int] = mapped_column(ForeignKey("budgets.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="cloud-infra")
    original_amount: Mapped[float] = mapped_column(Float, nullable=False)
    original_currency: Mapped[str] = mapped_column(String(10), nullable=False)
    applied_rate: Mapped[float] = mapped_column(Float, nullable=False)
    converted_amount: Mapped[float] = mapped_column(Float, nullable=False)
    rate_was_stale: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    budget: Mapped["Budget"] = relationship("Budget", back_populates="expenses")


class ExchangeRate(Base):
    """Historical and latest exchange rate observations for volatility & fallback calculation."""

    __tablename__ = "exchange_rates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    base_currency: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    target_currency: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="ecb-frankfurter")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        index=True,
    )


class AlertRule(Base):
    """User-configured threshold rule for FX rate movements or budget utilization."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    rule_type: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )  # FX_RATE_ABOVE, FX_RATE_BELOW, BUDGET_THRESHOLD
    base_currency: Mapped[str] = mapped_column(String(10), nullable=False, default="EUR")
    target_currency: Mapped[str] = mapped_column(String(10), nullable=False, default="HUF")
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    webhook_url: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AlertEvent(Base):
    """Audit trail of triggered alerts and their delivery lifecycle (SENT, FAILED_DLQ, REPLAYED)."""

    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("alert_rules.id"),
        nullable=True,
        index=True,
    )
    rule_type: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    current_value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="SENT",
    )  # SENT, FAILED_DLQ, REPLAYED
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    replayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
