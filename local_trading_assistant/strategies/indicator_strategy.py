from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from local_trading_assistant.config.settings import StrategySettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import (
    IncompleteMarketDataError,
    StaleMarketDataError,
)
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.strategies.base_strategy import BaseStrategy
from local_trading_assistant.strategies.indicators import calculate_indicators


class IndicatorStrategy(BaseStrategy):
    def __init__(self, settings: StrategySettings) -> None:
        self.settings = settings

    def evaluate(
        self, candles: pd.DataFrame, higher_timeframe_candles: pd.DataFrame
    ) -> TradingSignal:
        minimum = max(
            self.settings.indicators.ema_slow,
            self.settings.indicators.volume_period,
            self.settings.indicators.macd_slow + self.settings.indicators.macd_signal,
        )
        if len(candles) < minimum or len(higher_timeframe_candles) < minimum:
            raise IncompleteMarketDataError("No hay suficientes datos para calcular la señal")

        current = calculate_indicators(candles, self.settings.indicators)
        higher = calculate_indicators(higher_timeframe_candles, self.settings.indicators)
        last = current.iloc[-1]
        previous = current.iloc[-2]
        higher_last = higher.iloc[-1]
        timestamp = pd.Timestamp(last["timestamp"]).to_pydatetime()
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()
        timeframe = str(last.get("timeframe", "15m"))
        maximum_age = self.settings.maximum_data_age_seconds.get(timeframe, 7200)
        if age > maximum_age:
            raise StaleMarketDataError("Los datos están atrasados; no se genera recomendación")

        weights = self.settings.weights
        score = 0.0
        reasons_for: list[str] = []
        reasons_against: list[str] = []

        def add(condition: bool, points: float, positive: str, negative: str) -> None:
            nonlocal score
            if condition:
                score += points
                reasons_for.append(positive)
            else:
                reasons_against.append(negative)

        add(
            last["ema_fast"] > last["ema_slow"],
            weights.ema_trend,
            "EMA rápida por encima de EMA lenta",
            "La tendencia EMA no es favorable",
        )
        add(
            last["macd"] > last["macd_signal"]
            and last["macd_histogram"] > previous["macd_histogram"],
            weights.macd,
            "MACD positivo y aumentando",
            "MACD sin impulso alcista creciente",
        )
        add(
            self.settings.rsi_favorable_min
            <= last["rsi"]
            <= self.settings.rsi_favorable_max,
            weights.rsi,
            "RSI en rango favorable",
            "RSI fuera del rango favorable",
        )
        add(
            last["close"] > last["ema_fast"],
            weights.price_above_ema,
            "Precio por encima de EMA rápida",
            "Precio por debajo de EMA rápida",
        )
        add(
            last["volume"] > last["volume_average"],
            weights.volume,
            "Volumen superior al promedio",
            "Volumen no supera el promedio",
        )
        add(
            higher_last["ema_fast"] > higher_last["ema_slow"],
            weights.higher_timeframe,
            "Tendencia de 1 hora favorable",
            "Tendencia de 1 hora no favorable",
        )

        blockers: list[str] = []
        if last["rsi"] >= self.settings.rsi_extreme_high:
            blockers.append("RSI extremadamente alto")
        if (last["high"] - last["low"]) > (
            last["atr"] * self.settings.abnormal_candle_atr_multiple
        ):
            blockers.append("Vela anormalmente grande")
        if last["volume"] < (
            last["volume_average"] * self.settings.minimum_volume_ratio
        ):
            blockers.append("Volumen demasiado bajo")
        reasons_against.extend(blockers)

        action = (
            SignalAction.BUY
            if score >= self.settings.minimum_buy_score and not blockers
            else SignalAction.HOLD
        )
        return TradingSignal(
            symbol=str(last.get("symbol", "UNKNOWN")),
            timeframe=timeframe,
            action=action,
            score=score,
            observed_price=float(last["close"]),
            timestamp=timestamp,
            indicators={
                "ema_fast": float(last["ema_fast"]),
                "ema_slow": float(last["ema_slow"]),
                "rsi": float(last["rsi"]),
                "macd": float(last["macd"]),
                "macd_signal": float(last["macd_signal"]),
                "atr": float(last["atr"]),
                "volume_average": float(last["volume_average"]),
            },
            reasons_for=reasons_for,
            reasons_against=reasons_against,
            confidence=score / 100,
            source="technical_indicators",
            metadata={"blocked": bool(blockers), "blockers": blockers},
        )
