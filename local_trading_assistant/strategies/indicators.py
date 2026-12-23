from __future__ import annotations

import numpy as np
import pandas as pd

from local_trading_assistant.config.settings import (
    IndicatorSettings,
    ProfessionalAnalysisSettings,
)


def calculate_indicators(frame: pd.DataFrame, settings: IndicatorSettings) -> pd.DataFrame:
    required = {"open", "high", "low", "close", "volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"Faltan columnas OHLCV: {', '.join(sorted(missing))}")

    result = frame.copy()
    close = result["close"].astype(float)
    result["ema_fast"] = close.ewm(span=settings.ema_fast, adjust=False).mean()
    result["ema_slow"] = close.ewm(span=settings.ema_slow, adjust=False).mean()

    delta = close.diff()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)
    average_gain = gains.ewm(alpha=1 / settings.rsi_period, adjust=False).mean()
    average_loss = losses.ewm(alpha=1 / settings.rsi_period, adjust=False).mean()
    rs = average_gain / average_loss.replace(0, np.nan)
    result["rsi"] = (100 - (100 / (1 + rs))).where(average_loss.ne(0), 100.0)
    result.loc[average_gain.eq(0) & average_loss.eq(0), "rsi"] = 50.0

    macd_fast = close.ewm(span=settings.macd_fast, adjust=False).mean()
    macd_slow = close.ewm(span=settings.macd_slow, adjust=False).mean()
    result["macd"] = macd_fast - macd_slow
    result["macd_signal"] = result["macd"].ewm(span=settings.macd_signal, adjust=False).mean()
    result["macd_histogram"] = result["macd"] - result["macd_signal"]

    previous_close = close.shift(1)
    true_range = pd.concat(
        [
            result["high"] - result["low"],
            (result["high"] - previous_close).abs(),
            (result["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    result["atr"] = true_range.ewm(alpha=1 / settings.atr_period, adjust=False).mean()
    result["volume_average"] = result["volume"].rolling(settings.volume_period).mean()
    return result


def calculate_professional_indicators(
    frame: pd.DataFrame,
    indicator_settings: IndicatorSettings,
    professional: ProfessionalAnalysisSettings,
) -> pd.DataFrame:
    result = calculate_indicators(frame, indicator_settings)
    high = result["high"].astype(float)
    low = result["low"].astype(float)
    close = result["close"].astype(float)
    volume = result["volume"].astype(float)
    previous_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    upward = high.diff()
    downward = -low.diff()
    plus_dm = upward.where((upward > downward) & (upward > 0), 0.0)
    minus_dm = downward.where((downward > upward) & (downward > 0), 0.0)
    smoothed_tr = true_range.ewm(
        alpha=1 / professional.adx_period, adjust=False
    ).mean()
    plus_di = 100 * plus_dm.ewm(
        alpha=1 / professional.adx_period, adjust=False
    ).mean() / smoothed_tr.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(
        alpha=1 / professional.adx_period, adjust=False
    ).mean() / smoothed_tr.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    result["plus_di"] = plus_di
    result["minus_di"] = minus_di
    result["adx"] = dx.ewm(alpha=1 / professional.adx_period, adjust=False).mean()

    middle = close.rolling(professional.bollinger_period).mean()
    deviation = close.rolling(professional.bollinger_period).std(ddof=0)
    result["bollinger_middle"] = middle
    result["bollinger_upper"] = middle + professional.bollinger_std * deviation
    result["bollinger_lower"] = middle - professional.bollinger_std * deviation
    result["bollinger_bandwidth"] = (
        result["bollinger_upper"] - result["bollinger_lower"]
    ) / middle.replace(0, np.nan)

    rolling_low = low.rolling(professional.stochastic_period).min()
    rolling_high = high.rolling(professional.stochastic_period).max()
    stochastic_range = (rolling_high - rolling_low).replace(0, np.nan)
    result["stochastic_k"] = 100 * (close - rolling_low) / stochastic_range
    result["stochastic_d"] = result["stochastic_k"].rolling(3).mean()

    log_return = np.log(close / close.shift(1))
    result["return_1"] = close.pct_change()
    result["return_5"] = close.pct_change(5)
    result["return_20"] = close.pct_change(20)
    result["realized_volatility"] = log_return.rolling(
        professional.volatility_window
    ).std(ddof=0)
    result["atr_percent"] = result["atr"] / close.replace(0, np.nan)
    result["ema_slope_5"] = result["ema_fast"].pct_change(5) / 5
    result["volume_ratio"] = volume / result["volume_average"].replace(0, np.nan)
    result["support"] = low.shift(1).rolling(professional.structure_window).min()
    result["resistance"] = high.shift(1).rolling(
        professional.structure_window
    ).max()

    previous_open = result["open"].shift(1)
    previous_close_value = close.shift(1)
    bullish = (
        (close > result["open"])
        & (previous_close_value < previous_open)
        & (close >= previous_open)
        & (result["open"] <= previous_close_value)
    )
    bearish = (
        (close < result["open"])
        & (previous_close_value > previous_open)
        & (close <= previous_open)
        & (result["open"] >= previous_close_value)
    )
    result["bullish_engulfing"] = bullish
    result["bearish_engulfing"] = bearish
    return result
