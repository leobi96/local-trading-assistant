from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class BacktestConfig(BaseModel):
    symbol: str
    timeframe: str
    initial_capital: float = Field(gt=0)
    commission_rate: float = Field(ge=0, lt=0.1)
    slippage_rate: float = Field(ge=0, lt=0.1)
    capital_fraction: float = Field(gt=0, le=0.25)
    minimum_buy_score: float = Field(ge=0, le=100)
    exit_score: float = Field(ge=0, le=100)
    indicator_parameters: dict[str, int] = Field(default_factory=dict)


class BacktestTrade(BaseModel):
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    quantity: float
    entry_fee: float
    exit_fee: float
    gross_pnl: float
    net_pnl: float
    exit_reason: str
    capital_before_entry: float
    allocation_fraction: float


class BacktestResult(BaseModel):
    config: BacktestConfig
    started_at: datetime
    ended_at: datetime
    metrics: dict[str, float | int]
    trades: list[BacktestTrade]
    equity_curve: list[dict[str, float | str]]
    signal_scores: list[dict[str, float | str]]
    segment: str = "full"
