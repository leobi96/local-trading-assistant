from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from local_trading_assistant.core.models import TradingSignal


class MarketConstraints(BaseModel):
    minimum_amount: float = Field(gt=0)
    minimum_cost: float = Field(gt=0)
    amount_precision: int = Field(ge=0, le=18)
    price_precision: int = Field(ge=0, le=18)


class RiskState(BaseModel):
    capital: float = Field(gt=0)
    available_cash: float = Field(ge=0)
    realized_pnl_today: float = 0
    open_positions: int = Field(ge=0)
    consecutive_losses: int = Field(ge=0)
    locked_after_losses: bool = False
    last_loss_at: datetime | None = None
    emergency_stop: bool = False


class TradeRequest(BaseModel):
    signal: TradingSignal
    entry_price: float = Field(gt=0)
    atr: float = Field(gt=0)
    estimated_spread_rate: float = Field(default=0, ge=0)
    maximum_spread_rate: float = Field(default=0.005, ge=0)
    data_is_complete: bool = True
    market_is_available: bool = True
    duplicate_order: bool = False


class TradePlan(BaseModel):
    allowed: bool
    reason: str
    symbol: str
    entry_price: float
    quantity: float = 0
    stop_loss: float = 0
    take_profit: float = 0
    risk_dollars: float = 0
    risk_percentage: float = 0
    estimated_fee: float = 0
    estimated_slippage: float = 0
    capital_used: float = 0
    remaining_cash: float = 0
    entry_reason: str = ""
