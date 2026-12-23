from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator

from local_trading_assistant.core.enums import SignalAction


class Candle(BaseModel):
    symbol: str
    timeframe: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @field_validator("timestamp")
    @classmethod
    def timestamp_must_be_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class TradingSignal(BaseModel):
    symbol: str
    timeframe: str
    action: SignalAction
    score: float = Field(ge=0, le=100)
    observed_price: float = Field(gt=0)
    timestamp: datetime
    indicators: dict[str, float | None]
    reasons_for: list[str]
    reasons_against: list[str]
    confidence: float = Field(ge=0, le=1)
    source: str
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def signal_timestamp_must_be_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
