from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ConfigurationRecord(Base, TimestampMixin):
    __tablename__ = "configurations"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(100), unique=True)
    value: Mapped[dict] = mapped_column(JSON)


class CandleRecord(Base):
    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("exchange", "symbol", "timeframe", "timestamp"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(String(40), index=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SignalRecord(Base, TimestampMixin):
    __tablename__ = "signals"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    action: Mapped[str] = mapped_column(String(10))
    score: Mapped[float] = mapped_column(Float)
    observed_price: Mapped[float] = mapped_column(Float)
    signal_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict] = mapped_column(JSON)


class BalanceRecord(Base, TimestampMixin):
    __tablename__ = "balances"
    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(20))
    total: Mapped[float] = mapped_column(Float)
    available: Mapped[float] = mapped_column(Float)


class OrderRecord(Base, TimestampMixin):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(30))
    payload: Mapped[dict] = mapped_column(JSON)


class TradeRecord(Base, TimestampMixin):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30))
    side: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    fee: Mapped[float] = mapped_column(Float, default=0)


class PositionRecord(Base, TimestampMixin):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)


class BacktestResultRecord(Base, TimestampMixin):
    __tablename__ = "backtest_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    parameters: Mapped[dict] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON)


class RiskEventRecord(Base, TimestampMixin):
    __tablename__ = "risk_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(50))
    severity: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)


class AuditLogRecord(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )
    level: Mapped[str] = mapped_column(String(20))
    event: Mapped[str] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text)
    contains_secret: Mapped[bool] = mapped_column(Boolean, default=False)


class PaperAccountStateRecord(Base):
    __tablename__ = "paper_account_state"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    starting_capital: Mapped[float] = mapped_column(Float)
    available_cash: Mapped[float] = mapped_column(Float)
    realized_pnl_today: Mapped[float] = mapped_column(Float, default=0)
    pnl_date_utc: Mapped[str] = mapped_column(String(10))
    consecutive_losses: Mapped[int] = mapped_column(Integer, default=0)
    locked_after_losses: Mapped[bool] = mapped_column(Boolean, default=False)
    last_loss_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class PaperPositionStateRecord(Base):
    __tablename__ = "paper_position_state"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(unique=True, index=True)
    initial_stop: Mapped[float] = mapped_column(Float)
    highest_price: Mapped[float] = mapped_column(Float)
    entry_fee: Mapped[float] = mapped_column(Float)
    entry_reason: Mapped[str] = mapped_column(Text)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ExecutionStateRecord(Base):
    __tablename__ = "execution_state"
    environment: Mapped[str] = mapped_column(String(20), primary_key=True)
    halted: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class AssistedProposalRecord(Base):
    __tablename__ = "assisted_proposals"
    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), index=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    side: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    risk_dollars: Mapped[float] = mapped_column(Float)
    risk_percentage: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ConnectedRiskStateRecord(Base):
    __tablename__ = "connected_risk_state"
    environment: Mapped[str] = mapped_column(String(20), primary_key=True)
    realized_pnl_today: Mapped[float] = mapped_column(Float, default=0)
    day_start_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    pnl_date_utc: Mapped[str] = mapped_column(String(10))
    consecutive_losses: Mapped[int] = mapped_column(Integer, default=0)
    locked_after_losses: Mapped[bool] = mapped_column(Boolean, default=False)
    last_loss_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class AutomaticStateRecord(Base):
    __tablename__ = "automatic_state"
    environment: Mapped[str] = mapped_column(String(20), primary_key=True)
    unlocked: Mapped[bool] = mapped_column(Boolean, default=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    unlocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_cycle_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class NotificationEventRecord(Base):
    __tablename__ = "notification_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    channel: Mapped[str] = mapped_column(String(20), default="windows")
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    action: Mapped[str] = mapped_column(String(10))
    score: Mapped[float] = mapped_column(Float)
    observed_price: Mapped[float] = mapped_column(Float)
    review_url: Mapped[str] = mapped_column(String(255))
    signal_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )


class Mt5ProposalRecord(Base):
    __tablename__ = "mt5_proposals"
    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), index=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    volume: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    risk_dollars: Mapped[float] = mapped_column(Float)
    risk_percentage: Mapped[float] = mapped_column(Float)
    notional: Mapped[float] = mapped_column(Float)
    margin: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5AutomationStateRecord(Base):
    __tablename__ = "mt5_automation_state"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    armed: Mapped[bool] = mapped_column(Boolean, default=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False)
    assistance_required: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default="Bloqueado por defecto.")
    active_symbol: Mapped[str | None] = mapped_column(String(30), nullable=True)
    unlocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_cycle_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    worker_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_decision_key: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    entries_today: Mapped[int] = mapped_column(Integer, default=0)
    entry_date_utc: Mapped[str] = mapped_column(String(10), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5DecisionRecord(Base):
    __tablename__ = "mt5_decisions"
    decision_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    signal_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    status: Mapped[str] = mapped_column(String(30), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class PatternPerformanceRecord(Base):
    __tablename__ = "pattern_performance"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "timeframe",
            "pattern_code",
            "direction",
            "regime",
            "horizon_bars",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    pattern_code: Mapped[str] = mapped_column(String(50), index=True)
    pattern_name: Mapped[str] = mapped_column(String(80))
    direction: Mapped[str] = mapped_column(String(10))
    regime: Mapped[str] = mapped_column(String(30))
    horizon_bars: Mapped[int] = mapped_column(Integer)
    samples: Mapped[int] = mapped_column(Integer)
    wins: Mapped[int] = mapped_column(Integer)
    win_rate: Mapped[float] = mapped_column(Float)
    average_net_return: Mapped[float] = mapped_column(Float)
    average_win: Mapped[float] = mapped_column(Float)
    average_loss: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5ManagedPositionRecord(Base):
    __tablename__ = "mt5_managed_positions"
    ticket: Mapped[str] = mapped_column(String(40), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    entry_price: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float)
    initial_stop: Mapped[float] = mapped_column(Float)
    current_stop: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    highest_price: Mapped[float] = mapped_column(Float)
    break_even_activated: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    close_reason: Mapped[str] = mapped_column(Text, default="")
    last_action_key: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5CycleEventRecord(Base):
    __tablename__ = "mt5_cycle_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    action: Mapped[str] = mapped_column(String(40), index=True)
    symbol: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class Mt5ShadowOpportunityRecord(Base):
    __tablename__ = "mt5_shadow_opportunities"
    shadow_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    signal_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    entry_price: Mapped[float] = mapped_column(Float)
    bullish_score: Mapped[float] = mapped_column(Float)
    bearish_score: Mapped[float] = mapped_column(Float)
    quality_score: Mapped[float] = mapped_column(Float)
    regime: Mapped[str] = mapped_column(String(30))
    blockers: Mapped[list] = mapped_column(JSON, default=list)
    horizon_bars: Mapped[int] = mapped_column(Integer)
    estimated_cost_rate: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", index=True
    )
    exit_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    maximum_favorable_excursion: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    maximum_adverse_excursion: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    favorable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Mt5BearishShadowOpportunityRecord(Base):
    __tablename__ = "mt5_bearish_shadow_opportunities"
    shadow_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    signal_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    entry_price: Mapped[float] = mapped_column(Float)
    bullish_score: Mapped[float] = mapped_column(Float)
    bearish_score: Mapped[float] = mapped_column(Float)
    quality_score: Mapped[float] = mapped_column(Float)
    regime: Mapped[str] = mapped_column(String(30))
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    horizon_bars: Mapped[int] = mapped_column(Integer)
    estimated_cost_rate: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", index=True
    )
    exit_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    net_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    maximum_favorable_excursion: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    maximum_adverse_excursion: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    favorable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Mt5StagedLongSetupRecord(Base):
    __tablename__ = "mt5_staged_long_setups"
    setup_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    confirmation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), default="ARMED", index=True
    )
    armed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    trigger_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_reason: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5StagedWindowComparisonRecord(Base):
    __tablename__ = "mt5_staged_window_comparisons"
    setup_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    confirmation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    baseline_window_bars: Mapped[int] = mapped_column(Integer)
    comparison_window_bars: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", index=True
    )
    baseline_triggered: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    comparison_triggered: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    extra_trigger_in_comparison: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Mt5OpportunityFunnelRecord(Base):
    __tablename__ = "mt5_opportunity_funnel"
    funnel_key: Mapped[str] = mapped_column(String(180), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    category: Mapped[str] = mapped_column(String(30), index=True)
    timeframe: Mapped[str] = mapped_column(String(10))
    signal_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    market_status: Mapped[str] = mapped_column(String(30), index=True)
    stage: Mapped[str] = mapped_column(String(40), index=True)
    stage_rank: Mapped[int] = mapped_column(Integer, index=True)
    blockers: Mapped[list] = mapped_column(JSON, default=list)
    flags: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Mt5OpportunityValidationSnapshotRecord(Base):
    __tablename__ = "mt5_opportunity_validation_snapshots"
    snapshot_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    data_cutoff_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_samples: Mapped[int] = mapped_column(Integer, default=0)
    overall_status: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class MobileNotificationRecord(Base):
    __tablename__ = "mobile_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    channel: Mapped[str] = mapped_column(String(20), default="telegram")
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    external_message_id: Mapped[str | None] = mapped_column(
        String(80), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
