from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from local_trading_assistant.analysis.models import MarketRegime
from local_trading_assistant.analysis.professional_engine import (
    ProfessionalAnalysisEngine,
)
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import StaleMarketDataError
from local_trading_assistant.strategies.indicators import (
    calculate_professional_indicators,
)


def test_professional_indicators_are_causal(settings, rising_candles):
    original = rising_candles.iloc[:-1].copy()
    first = calculate_professional_indicators(
        original,
        settings.strategy.indicators,
        settings.professional,
    )
    second = calculate_professional_indicators(
        rising_candles,
        settings.strategy.indicators,
        settings.professional,
    ).iloc[:-1]
    for column in (
        "adx",
        "bollinger_upper",
        "stochastic_k",
        "realized_volatility",
        "support",
        "resistance",
    ):
        np.testing.assert_allclose(
            first[column].to_numpy(),
            second[column].to_numpy(),
            equal_nan=True,
        )


def test_professional_analysis_is_explainable_and_bounded(
    settings, rising_candles, rising_hourly_candles
):
    analysis = ProfessionalAnalysisEngine(settings).evaluate(
        rising_candles,
        rising_hourly_candles,
        category="forex",
        spread_rate=0.001,
    )
    assert analysis.action in {
        SignalAction.BUY,
        SignalAction.SELL,
        SignalAction.HOLD,
    }
    assert isinstance(analysis.regime, MarketRegime)
    assert 0 <= analysis.bullish_score <= 100
    assert 0 <= analysis.bearish_score <= 100
    assert 0 <= analysis.quality_score <= 100
    assert analysis.statistics
    assert analysis.indicators["adx"] is not None
    assert analysis.reasons or analysis.warnings


def test_high_spread_reduces_quality_and_blocks_execution(
    settings, rising_candles, rising_hourly_candles
):
    engine = ProfessionalAnalysisEngine(settings)
    normal = engine.evaluate(
        rising_candles,
        rising_hourly_candles,
        category="forex",
        spread_rate=0.001,
    )
    expensive = engine.evaluate(
        rising_candles,
        rising_hourly_candles,
        category="forex",
        spread_rate=0.05,
    )
    assert expensive.quality_score < normal.quality_score
    assert not expensive.execution_eligible
    assert "Spread superior al límite de riesgo" in expensive.warnings


def test_professional_signal_preserves_regime_and_quality(
    settings, rising_candles, rising_hourly_candles
):
    engine = ProfessionalAnalysisEngine(settings)
    analysis = engine.evaluate(
        rising_candles,
        rising_hourly_candles,
        category="indices",
    )
    signal = engine.to_signal(analysis)
    assert signal.source == "professional_multi_factor"
    assert signal.metadata["regime"] == analysis.regime.value
    assert signal.metadata["quality_score"] == analysis.quality_score
    if signal.action == SignalAction.SELL:
        assert not signal.metadata["execution_eligible"]


def test_professional_analysis_rejects_stale_bars(
    settings, rising_candles, rising_hourly_candles
):
    rising_candles["timestamp"] -= timedelta(days=2)
    with pytest.raises(StaleMarketDataError):
        ProfessionalAnalysisEngine(settings).evaluate(
            rising_candles,
            rising_hourly_candles,
        )


def test_professional_analysis_rejects_future_bars(
    settings, rising_candles, rising_hourly_candles
):
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    rising_candles["timestamp"] = pd.date_range(
        end=future, periods=len(rising_candles), freq="15min"
    )
    with pytest.raises(StaleMarketDataError, match="hora futura"):
        ProfessionalAnalysisEngine(settings).evaluate(
            rising_candles,
            rising_hourly_candles,
        )
