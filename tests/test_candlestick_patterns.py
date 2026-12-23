from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from local_trading_assistant.strategies.candlestick_patterns import (
    detect_candlestick_patterns,
)
from local_trading_assistant.analysis.professional_engine import (
    ProfessionalAnalysisEngine,
)


def _frame(trend: str) -> pd.DataFrame:
    count = 80
    close = (
        np.linspace(110, 100, count)
        if trend == "down"
        else np.linspace(100, 110, count)
    )
    open_ = close + 0.20 if trend == "down" else close - 0.20
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(
                end=datetime.now(timezone.utc), periods=count, freq="15min"
            ),
            "open": open_,
            "high": np.maximum(open_, close) + 0.30,
            "low": np.minimum(open_, close) - 0.30,
            "close": close,
            "volume": np.full(count, 100.0),
        }
    )


def _bar(
    frame: pd.DataFrame,
    index: int,
    open_: float,
    high: float,
    low: float,
    close: float,
) -> None:
    frame.loc[frame.index[index], ["open", "high", "low", "close", "volume"]] = [
        open_,
        high,
        low,
        close,
        150,
    ]


def _bullish_engulfing(frame):
    _bar(frame, -2, 102, 102.2, 99.8, 100)
    _bar(frame, -1, 99.5, 102.7, 99.3, 102.5)


def _bearish_engulfing(frame):
    _bar(frame, -2, 100, 102.2, 99.8, 102)
    _bar(frame, -1, 102.5, 102.7, 99.3, 99.5)


def _hammer(frame):
    _bar(frame, -1, 100, 100.3, 99.0, 100.2)


def _inverted_hammer(frame):
    _bar(frame, -1, 100, 101.2, 99.9, 100.2)


def _piercing(frame):
    _bar(frame, -2, 102, 102.2, 99.8, 100)
    _bar(frame, -1, 99.9, 101.4, 99.7, 101.2)


def _dark_cloud(frame):
    _bar(frame, -2, 100, 102.2, 99.8, 102)
    _bar(frame, -1, 102.1, 102.3, 100.6, 100.8)


def _bullish_harami(frame):
    _bar(frame, -2, 102, 102.2, 99.8, 100)
    _bar(frame, -1, 100.4, 101.4, 100.2, 101.2)


def _bearish_harami(frame):
    _bar(frame, -2, 100, 102.2, 99.8, 102)
    _bar(frame, -1, 101.6, 101.8, 100.6, 100.8)


def _bullish_marubozu(frame):
    _bar(frame, -1, 100, 102.05, 99.95, 102)


def _bearish_marubozu(frame):
    _bar(frame, -1, 102, 102.05, 99.95, 100)


def _morning_star(frame):
    _bar(frame, -3, 103, 103.2, 99.8, 100)
    _bar(frame, -2, 100.2, 100.5, 100.0, 100.3)
    _bar(frame, -1, 100.4, 102.2, 100.2, 102)


def _evening_star(frame):
    _bar(frame, -3, 100, 103.2, 99.8, 103)
    _bar(frame, -2, 102.7, 103.0, 102.5, 102.8)
    _bar(frame, -1, 102.6, 102.8, 100.8, 101)


def _three_white_soldiers(frame):
    _bar(frame, -3, 99, 100.2, 98.8, 100)
    _bar(frame, -2, 99.5, 101.2, 99.3, 101)
    _bar(frame, -1, 100.5, 102.2, 100.3, 102)


def _three_black_crows(frame):
    _bar(frame, -3, 111, 111.2, 109.8, 110)
    _bar(frame, -2, 110.5, 110.7, 108.8, 109)
    _bar(frame, -1, 109.5, 109.7, 107.8, 108)


def _tweezer_bottom(frame):
    _bar(frame, -2, 101, 101.2, 99.7, 100)
    _bar(frame, -1, 100, 101.2, 99.72, 101)


def _tweezer_top(frame):
    _bar(frame, -2, 109, 110.3, 108.8, 110)
    _bar(frame, -1, 110, 110.28, 108.8, 109)


CASES: list[tuple[str, str, Callable[[pd.DataFrame], None]]] = [
    ("bullish_engulfing", "down", _bullish_engulfing),
    ("bearish_engulfing", "up", _bearish_engulfing),
    ("hammer", "down", _hammer),
    ("hanging_man", "up", _hammer),
    ("inverted_hammer", "down", _inverted_hammer),
    ("shooting_star", "up", _inverted_hammer),
    ("piercing_line", "down", _piercing),
    ("dark_cloud_cover", "up", _dark_cloud),
    ("bullish_harami", "down", _bullish_harami),
    ("bearish_harami", "up", _bearish_harami),
    ("bullish_marubozu", "down", _bullish_marubozu),
    ("bearish_marubozu", "up", _bearish_marubozu),
    ("morning_star", "down", _morning_star),
    ("evening_star", "up", _evening_star),
    ("three_white_soldiers", "down", _three_white_soldiers),
    ("three_black_crows", "up", _three_black_crows),
    ("tweezer_bottom", "down", _tweezer_bottom),
    ("tweezer_top", "up", _tweezer_top),
]


@pytest.mark.parametrize(("expected", "trend", "builder"), CASES)
def test_detects_supported_pattern(settings, expected, trend, builder):
    frame = _frame(trend)
    builder(frame)
    matches = detect_candlestick_patterns(
        frame, settings.professional.candlestick_patterns
    )
    assert expected in {match.code for match in matches}


def test_patterns_use_only_the_supplied_closed_bars(settings):
    frame = _frame("down")
    _bullish_engulfing(frame)
    original = detect_candlestick_patterns(
        frame, settings.professional.candlestick_patterns
    )
    future = pd.concat([frame, _frame("up").tail(1)], ignore_index=True)
    repeated = detect_candlestick_patterns(
        future.iloc[:-1], settings.professional.candlestick_patterns
    )
    assert original == repeated


def test_random_small_bodies_do_not_invent_reversal(settings):
    frame = _frame("up")
    _bar(frame, -1, 110, 110.2, 109.8, 110.01)
    matches = detect_candlestick_patterns(
        frame, settings.professional.candlestick_patterns
    )
    assert not matches


def test_professional_signal_exposes_pattern_evidence(settings):
    primary = _frame("down")
    _bullish_engulfing(primary)
    primary["symbol"] = settings.mt5.symbol
    primary["timeframe"] = "15m"
    higher = _frame("up")
    higher["timestamp"] = pd.date_range(
        end=datetime.now(timezone.utc), periods=len(higher), freq="1h"
    )
    higher["symbol"] = settings.mt5.symbol
    higher["timeframe"] = "1h"

    engine = ProfessionalAnalysisEngine(settings)
    analysis = engine.evaluate(primary, higher, category="forex")
    signal = engine.to_signal(analysis)

    assert "bullish_engulfing" in {
        pattern.code for pattern in analysis.patterns
    }
    assert signal.metadata["patterns"] == [
        pattern.model_dump() for pattern in analysis.patterns
    ]
