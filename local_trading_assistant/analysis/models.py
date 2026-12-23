from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from local_trading_assistant.core.enums import SignalAction


class MarketRegime(StrEnum):
    TREND_UP = "TREND_UP"
    TREND_DOWN = "TREND_DOWN"
    RANGE = "RANGE"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    TRANSITION = "TRANSITION"


class PatternEvidence(BaseModel):
    code: str
    name: str
    direction: str
    strength: float = Field(ge=0, le=100)
    explanation: str
    bars: int = Field(ge=1, le=3)


class PatternPerformanceEvidence(BaseModel):
    pattern_code: str
    pattern_name: str
    direction: str
    regime: str
    horizon_bars: int
    samples: int
    wins: int
    win_rate: float = Field(ge=0, le=1)
    average_net_return: float
    average_win: float
    average_loss: float
    status: str


class MultiTimeframeContext(BaseModel):
    zone_bias: str
    higher_timeframe_bias: str
    hourly_structure: str
    fifteen_minute_confirmation: bool
    five_minute_entry: bool
    long_ready: bool
    daily_support: float
    daily_resistance: float
    four_hour_support: float
    four_hour_resistance: float
    fifteen_minute_timestamp: datetime | None = None
    five_minute_timestamp: datetime | None = None
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ProfessionalAnalysis(BaseModel):
    symbol: str
    category: str
    timeframe: str
    timestamp: datetime
    price: float
    action: SignalAction
    bullish_score: float = Field(ge=0, le=100)
    bearish_score: float = Field(ge=0, le=100)
    quality_score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=1)
    regime: MarketRegime
    statistics: dict[str, float | str | None]
    indicators: dict[str, float | None]
    patterns: list[PatternEvidence] = Field(default_factory=list)
    pattern_performance: list[PatternPerformanceEvidence] = Field(
        default_factory=list
    )
    reasons: list[str]
    warnings: list[str]
    execution_eligible: bool = False
    multi_timeframe: MultiTimeframeContext | None = None
