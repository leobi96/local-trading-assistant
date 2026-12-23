from __future__ import annotations

import pandas as pd

from local_trading_assistant.analysis.models import MultiTimeframeContext
from local_trading_assistant.config.settings import MultiTimeframeSettings
from local_trading_assistant.core.exceptions import IncompleteMarketDataError


class MultiTimeframeAnalyzer:
    """Top-down long-only context built exclusively from closed candles."""

    def __init__(self, settings: MultiTimeframeSettings) -> None:
        self.settings = settings

    def evaluate(
        self,
        daily: pd.DataFrame,
        four_hour: pd.DataFrame,
        hourly: pd.DataFrame,
        fifteen: pd.DataFrame,
        five: pd.DataFrame,
    ) -> MultiTimeframeContext:
        frames = (daily, four_hour, hourly, fifteen, five)
        required = max(
            self.settings.zone_lookback + 1,
            self.settings.zone_atr_period + 2,
            self.settings.structure_window * 2,
        )
        if any(len(frame) < required for frame in frames):
            raise IncompleteMarketDataError(
                "No hay suficientes velas cerradas para el análisis multitemporal."
            )

        daily_support, daily_resistance, daily_atr = _zone(
            daily,
            self.settings.zone_lookback,
            self.settings.zone_atr_period,
        )
        h4_support, h4_resistance, h4_atr = _zone(
            four_hour,
            self.settings.zone_lookback,
            self.settings.zone_atr_period,
        )
        price = float(five.iloc[-1]["close"])
        near_demand = (
            price <= daily_support
            + daily_atr * self.settings.zone_proximity_atr
            or price
            <= h4_support + h4_atr * self.settings.zone_proximity_atr
        )
        near_supply = (
            price >= daily_resistance
            - daily_atr * self.settings.zone_proximity_atr
            or price
            >= h4_resistance - h4_atr * self.settings.zone_proximity_atr
        )
        zone_bias = (
            "DEMAND"
            if near_demand and not near_supply
            else "SUPPLY"
            if near_supply and not near_demand
            else "NEUTRAL"
        )
        daily_direction = _direction(daily)
        h4_direction = _direction(four_hour)
        higher_bias = (
            daily_direction
            if daily_direction == h4_direction
            else "NEUTRAL"
        )
        hourly_structure = _structure(
            hourly, self.settings.structure_window
        )
        m15_confirmation = _bullish_breakout(
            fifteen, self.settings.confirmation_breakout_bars
        )
        m5_entry = _bullish_breakout(
            five, self.settings.entry_breakout_bars
        )
        long_ready = bool(
            zone_bias != "SUPPLY"
            and higher_bias != "BEARISH"
            and hourly_structure == "BULLISH"
            and m15_confirmation
            and m5_entry
        )

        reasons = []
        warnings = []
        if zone_bias == "DEMAND":
            reasons.append("D1/H4 sitúan el precio cerca de una zona de demanda.")
        elif zone_bias == "SUPPLY":
            warnings.append("D1/H4 sitúan el precio cerca de una zona de oferta.")
        if higher_bias == "BULLISH":
            reasons.append("D1 y H4 mantienen sesgo alcista.")
        elif higher_bias == "BEARISH":
            warnings.append("D1 y H4 mantienen sesgo bajista.")
        if hourly_structure == "BULLISH":
            reasons.append("H1 presenta máximos y mínimos crecientes.")
        else:
            warnings.append(
                f"La estructura H1 no es alcista ({hourly_structure})."
            )
        if m15_confirmation:
            reasons.append("M15 confirmó ruptura alcista con vela cerrada.")
        else:
            warnings.append("M15 todavía no confirmó una ruptura alcista.")
        if m5_entry:
            reasons.append("M5 activó el disparo de entrada sobre máximos previos.")
        else:
            warnings.append("M5 todavía no activó el disparo de entrada.")

        return MultiTimeframeContext(
            zone_bias=zone_bias,
            higher_timeframe_bias=higher_bias,
            hourly_structure=hourly_structure,
            fifteen_minute_confirmation=m15_confirmation,
            five_minute_entry=m5_entry,
            long_ready=long_ready,
            daily_support=daily_support,
            daily_resistance=daily_resistance,
            four_hour_support=h4_support,
            four_hour_resistance=h4_resistance,
            fifteen_minute_timestamp=pd.Timestamp(
                fifteen.iloc[-1]["timestamp"]
            ).to_pydatetime(),
            five_minute_timestamp=pd.Timestamp(
                five.iloc[-1]["timestamp"]
            ).to_pydatetime(),
            reasons=reasons,
            warnings=warnings,
        )


def _zone(
    frame: pd.DataFrame, lookback: int, atr_period: int
) -> tuple[float, float, float]:
    history = frame.iloc[-(lookback + 1) : -1]
    support = float(history["low"].min())
    resistance = float(history["high"].max())
    previous_close = frame["close"].shift(1)
    true_range = pd.concat(
        (
            frame["high"] - frame["low"],
            (frame["high"] - previous_close).abs(),
            (frame["low"] - previous_close).abs(),
        ),
        axis=1,
    ).max(axis=1)
    atr = float(true_range.iloc[:-1].tail(atr_period).mean())
    return support, resistance, atr


def _direction(frame: pd.DataFrame) -> str:
    recent = frame.iloc[-6:-1]
    slope = float(recent["close"].iloc[-1] - recent["close"].iloc[0])
    midpoint = float(
        (
            recent["high"].max()
            + recent["low"].min()
        )
        / 2
    )
    close = float(frame.iloc[-1]["close"])
    if slope > 0 and close > midpoint:
        return "BULLISH"
    if slope < 0 and close < midpoint:
        return "BEARISH"
    return "NEUTRAL"


def _structure(frame: pd.DataFrame, window: int) -> str:
    previous = frame.iloc[-(window * 2) : -window]
    recent = frame.iloc[-window:]
    higher_high = recent["high"].max() > previous["high"].max()
    higher_low = recent["low"].min() > previous["low"].min()
    lower_high = recent["high"].max() < previous["high"].max()
    lower_low = recent["low"].min() < previous["low"].min()
    if higher_high and higher_low:
        return "BULLISH"
    if lower_high and lower_low:
        return "BEARISH"
    return "TRANSITION"


def _bullish_breakout(frame: pd.DataFrame, lookback: int) -> bool:
    current = frame.iloc[-1]
    previous_high = float(frame.iloc[-(lookback + 1) : -1]["high"].max())
    return bool(
        float(current["close"]) > previous_high
        and float(current["close"]) > float(current["open"])
    )
