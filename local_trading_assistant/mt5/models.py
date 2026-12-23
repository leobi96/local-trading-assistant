from __future__ import annotations

from pydantic import BaseModel


class Mt5AccountSnapshot(BaseModel):
    login_masked: str
    server: str
    currency: str
    balance: float
    equity: float
    free_margin: float
    leverage: int
    trade_mode: str
    trade_allowed: bool
    expert_trading_allowed: bool


class Mt5ConnectionSnapshot(BaseModel):
    connected: bool
    terminal_name: str
    terminal_path: str
    account: Mt5AccountSnapshot
