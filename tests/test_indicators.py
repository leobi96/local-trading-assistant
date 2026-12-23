import numpy as np
import pandas as pd

from local_trading_assistant.strategies.indicators import calculate_indicators


def test_indicators_preserve_rows_and_create_expected_columns(settings, rising_candles):
    result = calculate_indicators(rising_candles, settings.strategy.indicators)
    assert len(result) == len(rising_candles)
    assert {
        "ema_fast",
        "ema_slow",
        "rsi",
        "macd",
        "macd_signal",
        "atr",
        "volume_average",
    }.issubset(result.columns)
    assert result["rsi"].dropna().between(0, 100).all()
    assert (result["atr"].dropna() >= 0).all()


def test_indicators_do_not_change_past_when_future_is_appended(settings, rising_candles):
    original = rising_candles.iloc[:-1].copy()
    first = calculate_indicators(original, settings.strategy.indicators)
    second = calculate_indicators(rising_candles, settings.strategy.indicators).iloc[:-1]
    for column in ["ema_fast", "ema_slow", "rsi", "macd", "atr"]:
        np.testing.assert_allclose(
            first[column].to_numpy(),
            second[column].to_numpy(),
            equal_nan=True,
        )


def test_missing_ohlcv_column_is_rejected(settings, rising_candles):
    frame = rising_candles.drop(columns=["volume"])
    try:
        calculate_indicators(frame, settings.strategy.indicators)
    except ValueError as exc:
        assert "volume" in str(exc)
    else:
        raise AssertionError("Debió rechazar datos incompletos")
