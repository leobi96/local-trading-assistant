from __future__ import annotations

import numpy as np
import pandas as pd

from local_trading_assistant.analysis.models import (
    MarketRegime,
    MultiTimeframeContext,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.multi_timeframe import (
    MultiTimeframeAnalyzer,
)
from local_trading_assistant.analysis.scanner import (
    apply_multi_timeframe_gate,
)
from local_trading_assistant.core.enums import SignalAction


def frame(*, bullish: bool = True, breakout: bool = True) -> pd.DataFrame:
    count = 60
    direction = 1 if bullish else -1
    close = 100 + direction * np.arange(count, dtype=float)
    open_price = close - direction * 0.4
    high = close + 0.5
    low = close - 0.5
    if not breakout:
        close[-1] = close[-2]
        open_price[-1] = close[-1] + 0.1
        high[-1] = close[-1] + 0.2
        low[-1] = close[-1] - 0.2
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(
                "2026-01-01", periods=count, freq="5min", tz="UTC"
            ),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": np.full(count, 1000.0),
        }
    )


def wide_higher_frame() -> pd.DataFrame:
    result = frame()
    result["high"] = result["close"] + 100
    result["low"] = result["close"] - 100
    return result


def test_top_down_alignment_requires_all_four_layers(settings):
    analyzer = MultiTimeframeAnalyzer(
        settings.professional.multi_timeframe
    )
    result = analyzer.evaluate(
        wide_higher_frame(),
        wide_higher_frame(),
        frame(),
        frame(),
        frame(),
    )
    assert result.zone_bias == "NEUTRAL"
    assert result.higher_timeframe_bias == "BULLISH"
    assert result.hourly_structure == "BULLISH"
    assert result.fifteen_minute_confirmation is True
    assert result.five_minute_entry is True
    assert result.long_ready is True


def test_bearish_hourly_structure_blocks_long_entry(settings):
    analyzer = MultiTimeframeAnalyzer(
        settings.professional.multi_timeframe
    )
    result = analyzer.evaluate(
        wide_higher_frame(),
        wide_higher_frame(),
        frame(bullish=False),
        frame(),
        frame(),
    )
    assert result.hourly_structure == "BEARISH"
    assert result.long_ready is False


def test_zone_levels_never_use_current_decision_bar(settings):
    analyzer = MultiTimeframeAnalyzer(
        settings.professional.multi_timeframe
    )
    daily = wide_higher_frame()
    original = analyzer.evaluate(
        daily,
        wide_higher_frame(),
        frame(),
        frame(),
        frame(),
    )
    changed = daily.copy()
    changed.loc[changed.index[-1], "high"] = 1_000_000
    changed.loc[changed.index[-1], "low"] = 0.0001
    recalculated = analyzer.evaluate(
        changed,
        wide_higher_frame(),
        frame(),
        frame(),
        frame(),
    )
    assert recalculated.daily_support == original.daily_support
    assert recalculated.daily_resistance == original.daily_resistance


def test_missing_m5_breakout_blocks_entry(settings):
    analyzer = MultiTimeframeAnalyzer(
        settings.professional.multi_timeframe
    )
    result = analyzer.evaluate(
        wide_higher_frame(),
        wide_higher_frame(),
        frame(),
        frame(),
        frame(breakout=False),
    )
    assert result.five_minute_entry is False
    assert result.long_ready is False


def analysis(action: SignalAction = SignalAction.BUY) -> ProfessionalAnalysis:
    return ProfessionalAnalysis(
        symbol="ETHUSD",
        category="cripto_cfd",
        timeframe="15m",
        timestamp=pd.Timestamp("2026-01-01", tz="UTC").to_pydatetime(),
        price=1900,
        action=action,
        bullish_score=75,
        bearish_score=0,
        quality_score=100,
        confidence=0.75,
        regime=MarketRegime.TREND_UP,
        statistics={},
        indicators={},
        reasons=["Señal base"],
        warnings=[],
        execution_eligible=True,
    )


def context(*, ready: bool) -> MultiTimeframeContext:
    return MultiTimeframeContext(
        zone_bias="NEUTRAL",
        higher_timeframe_bias="BULLISH",
        hourly_structure="BULLISH" if ready else "TRANSITION",
        fifteen_minute_confirmation=ready,
        five_minute_entry=ready,
        long_ready=ready,
        daily_support=1800,
        daily_resistance=2100,
        four_hour_support=1850,
        four_hour_resistance=2000,
        reasons=["Alineado"] if ready else [],
        warnings=[] if ready else ["Falta confirmación"],
    )


def test_misaligned_context_blocks_only_new_buy():
    blocked = apply_multi_timeframe_gate(
        analysis(), context(ready=False), require_for_buy=True
    )
    assert blocked.action == SignalAction.HOLD
    assert blocked.execution_eligible is False
    assert "D1/H4" in blocked.warnings[0]

    sell = apply_multi_timeframe_gate(
        analysis(SignalAction.SELL),
        context(ready=False),
        require_for_buy=True,
    )
    assert sell.action == SignalAction.SELL


def test_aligned_context_preserves_buy_and_adds_explanation():
    allowed = apply_multi_timeframe_gate(
        analysis(), context(ready=True), require_for_buy=True
    )
    assert allowed.action == SignalAction.BUY
    assert allowed.execution_eligible is True
    assert "Alineado" in allowed.reasons
