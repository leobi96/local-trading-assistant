from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Mt5TradePlan(BaseModel):
    allowed: bool
    reason: str
    symbol: str
    volume: float = 0
    entry_price: float = 0
    stop_loss: float = 0
    take_profit: float = 0
    risk_dollars: float = 0
    risk_percentage: float = 0
    notional: float = 0
    margin: float = 0


class Mt5OrderRequest(BaseModel):
    client_order_id: str
    symbol: str
    volume: float = Field(gt=0)
    price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float = Field(gt=0)


class Mt5ExecutionResult(BaseModel):
    client_order_id: str
    status: str
    ticket: str | None = None
    filled_volume: float = 0
    price: float = 0
    message: str = ""


class Mt5AssistedProposal(BaseModel):
    id: str
    status: str
    symbol: str
    volume: float
    entry_price: float
    stop_loss: float
    take_profit: float
    risk_dollars: float
    risk_percentage: float
    notional: float
    margin: float
    reason: str
    expires_at: datetime
    confirmation_phrase: str
    order_status: str | None = None
