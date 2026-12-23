from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SandboxOrderRequest(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    amount: float = Field(gt=0)
    price: float = Field(gt=0)
    client_order_id: str | None = None


class ExecutionResult(BaseModel):
    client_order_id: str
    status: str
    exchange_order_id: str | None = None
    filled: float = 0
    remaining: float = 0
    message: str = ""
