from datetime import timedelta

import pytest

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import StaleMarketDataError
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy


def test_strategy_returns_explainable_signal(
    settings, rising_candles, rising_hourly_candles
):
    signal = IndicatorStrategy(settings.strategy).evaluate(
        rising_candles, rising_hourly_candles
    )
    assert signal.action in {SignalAction.BUY, SignalAction.HOLD}
    assert 0 <= signal.score <= 100
    assert signal.reasons_for
    assert signal.reasons_against
    assert signal.source == "technical_indicators"


def test_extremely_high_rsi_blocks_buy(
    settings, rising_candles, rising_hourly_candles
):
    rising_candles["close"] = range(100, 100 + len(rising_candles))
    rising_candles["open"] = rising_candles["close"] - 0.1
    rising_candles["high"] = rising_candles["close"] + 0.2
    rising_candles["low"] = rising_candles["close"] - 0.2
    signal = IndicatorStrategy(settings.strategy).evaluate(
        rising_candles, rising_hourly_candles
    )
    assert signal.action is SignalAction.HOLD
    assert "RSI extremadamente alto" in signal.reasons_against


def test_stale_data_is_rejected(settings, rising_candles, rising_hourly_candles):
    rising_candles["timestamp"] = rising_candles["timestamp"] - timedelta(days=2)
    with pytest.raises(StaleMarketDataError):
        IndicatorStrategy(settings.strategy).evaluate(
            rising_candles, rising_hourly_candles
        )
