from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class AssistedProposal(BaseModel):
    id: str
    status: str
    symbol: str
    side: str
    quantity: float
    entry_price: float
    stop_loss: float
    take_profit: float
    risk_dollars: float
    risk_percentage: float
    estimated_fee: float
    estimated_slippage: float
    remaining_cash: float
    reason: str
    expires_at: datetime
    confirmation_phrase: str
    order_status: str | None = None
