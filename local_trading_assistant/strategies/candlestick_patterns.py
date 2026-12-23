from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from local_trading_assistant.config.settings import CandlestickPatternSettings


class PatternDirection(StrEnum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"


@dataclass(frozen=True)
class CandlestickPatternMatch:
    code: str
    name: str
    direction: PatternDirection
    strength: float
    explanation: str
    bars: int


def detect_candlestick_patterns(
    frame: pd.DataFrame,
    settings: CandlestickPatternSettings,
) -> list[CandlestickPatternMatch]:
    """Detect patterns ending on the last closed bar without future data."""
    required = {"open", "high", "low", "close", "volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(
            f"Faltan columnas OHLCV para patrones: {', '.join(sorted(missing))}"
        )
    if not settings.enabled or len(frame) < settings.trend_lookback + 3:
        return []

    data = frame.reset_index(drop=True)
    last = data.iloc[-1]
    previous = data.iloc[-2]
    third = data.iloc[-3]
    atr = _atr(data, settings.atr_period)
    volume_confirmed = _volume_confirmed(data, settings.volume_period)
    matches: list[CandlestickPatternMatch] = []

    def add(
        condition: bool,
        code: str,
        name: str,
        direction: PatternDirection,
        explanation: str,
        bars: int,
        *,
        context_confirmed: bool = True,
        geometry_bonus: float = 0,
    ) -> None:
        if not condition:
            return
        strength = 55 + geometry_bonus
        if context_confirmed:
            strength += 20
        if volume_confirmed:
            strength += 10
        matches.append(
            CandlestickPatternMatch(
                code=code,
                name=name,
                direction=direction,
                strength=min(100.0, strength),
                explanation=explanation,
                bars=bars,
            )
        )

    down_before_1 = _trend_is(
        data, len(data) - 1, settings, direction=PatternDirection.BEARISH
    )
    up_before_1 = _trend_is(
        data, len(data) - 1, settings, direction=PatternDirection.BULLISH
    )
    down_before_2 = _trend_is(
        data, len(data) - 2, settings, direction=PatternDirection.BEARISH
    )
    up_before_2 = _trend_is(
        data, len(data) - 2, settings, direction=PatternDirection.BULLISH
    )
    down_before_3 = _trend_is(
        data, len(data) - 3, settings, direction=PatternDirection.BEARISH
    )
    up_before_3 = _trend_is(
        data, len(data) - 3, settings, direction=PatternDirection.BULLISH
    )

    previous_bearish = _bearish(previous)
    previous_bullish = _bullish(previous)
    last_bullish = _bullish(last)
    last_bearish = _bearish(last)

    add(
        previous_bearish
        and last_bullish
        and _body_low(last) <= _body_low(previous)
        and _body_high(last) >= _body_high(previous),
        "bullish_engulfing",
        "Envolvente alcista",
        PatternDirection.BULLISH,
        "El cuerpo comprador cubre por completo el cuerpo vendedor anterior.",
        2,
        context_confirmed=down_before_2,
        geometry_bonus=10,
    )
    add(
        previous_bullish
        and last_bearish
        and _body_low(last) <= _body_low(previous)
        and _body_high(last) >= _body_high(previous),
        "bearish_engulfing",
        "Envolvente bajista",
        PatternDirection.BEARISH,
        "El cuerpo vendedor cubre por completo el cuerpo comprador anterior.",
        2,
        context_confirmed=up_before_2,
        geometry_bonus=10,
    )

    hammer_shape = _hammer_shape(last, settings)
    inverted_shape = _inverted_hammer_shape(last, settings)
    add(
        hammer_shape and down_before_1,
        "hammer",
        "Martillo",
        PatternDirection.BULLISH,
        "Rechazo de mínimos después de una secuencia descendente.",
        1,
        geometry_bonus=5,
    )
    add(
        hammer_shape and up_before_1,
        "hanging_man",
        "Martillo colgante",
        PatternDirection.BEARISH,
        "Rechazo intrabar tras una subida; advierte posible agotamiento.",
        1,
        geometry_bonus=5,
    )
    add(
        inverted_shape and down_before_1,
        "inverted_hammer",
        "Martillo invertido",
        PatternDirection.BULLISH,
        "Intento comprador visible después de una secuencia descendente.",
        1,
        geometry_bonus=5,
    )
    add(
        inverted_shape and up_before_1,
        "shooting_star",
        "Estrella fugaz",
        PatternDirection.BEARISH,
        "Rechazo de máximos después de una secuencia ascendente.",
        1,
        geometry_bonus=5,
    )

    previous_body = _body(previous)
    add(
        previous_bearish
        and last_bullish
        and float(last["open"]) <= float(previous["close"]) + atr * 0.1
        and float(last["close"]) > _body_midpoint(previous)
        and float(last["close"]) < float(previous["open"]),
        "piercing_line",
        "Pauta penetrante",
        PatternDirection.BULLISH,
        "La recuperación alcista supera la mitad del cuerpo bajista anterior.",
        2,
        context_confirmed=down_before_2,
        geometry_bonus=5,
    )
    add(
        previous_bullish
        and last_bearish
        and float(last["open"]) >= float(previous["close"]) - atr * 0.1
        and float(last["close"]) < _body_midpoint(previous)
        and float(last["close"]) > float(previous["open"]),
        "dark_cloud_cover",
        "Cubierta de nube oscura",
        PatternDirection.BEARISH,
        "La caída bajista atraviesa la mitad del cuerpo alcista anterior.",
        2,
        context_confirmed=up_before_2,
        geometry_bonus=5,
    )

    add(
        previous_bearish
        and last_bullish
        and _body(last) <= previous_body * settings.harami_body_fraction
        and _body_low(last) >= _body_low(previous)
        and _body_high(last) <= _body_high(previous),
        "bullish_harami",
        "Harami alcista",
        PatternDirection.BULLISH,
        "El cuerpo comprador pequeño queda contenido dentro del vendedor anterior.",
        2,
        context_confirmed=down_before_2,
    )
    add(
        previous_bullish
        and last_bearish
        and _body(last) <= previous_body * settings.harami_body_fraction
        and _body_low(last) >= _body_low(previous)
        and _body_high(last) <= _body_high(previous),
        "bearish_harami",
        "Harami bajista",
        PatternDirection.BEARISH,
        "El cuerpo vendedor pequeño queda contenido dentro del comprador anterior.",
        2,
        context_confirmed=up_before_2,
    )

    add(
        last_bullish and _body_ratio(last) >= settings.marubozu_body_ratio,
        "bullish_marubozu",
        "Marubozu alcista",
        PatternDirection.BULLISH,
        "Cuerpo comprador dominante con sombras reducidas.",
        1,
        context_confirmed=True,
        geometry_bonus=5,
    )
    add(
        last_bearish and _body_ratio(last) >= settings.marubozu_body_ratio,
        "bearish_marubozu",
        "Marubozu bajista",
        PatternDirection.BEARISH,
        "Cuerpo vendedor dominante con sombras reducidas.",
        1,
        context_confirmed=True,
        geometry_bonus=5,
    )

    middle_small = _body_ratio(previous) <= settings.small_body_ratio
    first_long_bearish = _bearish(third) and _body_ratio(third) >= settings.long_body_ratio
    first_long_bullish = _bullish(third) and _body_ratio(third) >= settings.long_body_ratio
    add(
        first_long_bearish
        and middle_small
        and last_bullish
        and float(last["close"]) > _body_midpoint(third),
        "morning_star",
        "Estrella de la mañana",
        PatternDirection.BULLISH,
        "Indecisión seguida de recuperación sobre la mitad de la primera vela.",
        3,
        context_confirmed=down_before_3,
        geometry_bonus=10,
    )
    add(
        first_long_bullish
        and middle_small
        and last_bearish
        and float(last["close"]) < _body_midpoint(third),
        "evening_star",
        "Estrella de la tarde",
        PatternDirection.BEARISH,
        "Indecisión seguida de caída bajo la mitad de la primera vela.",
        3,
        context_confirmed=up_before_3,
        geometry_bonus=10,
    )

    three_bullish = all(_bullish(row) for row in (third, previous, last))
    three_bearish = all(_bearish(row) for row in (third, previous, last))
    add(
        three_bullish
        and float(third["close"]) < float(previous["close"]) < float(last["close"])
        and _opens_inside_previous_body(previous, third)
        and _opens_inside_previous_body(last, previous),
        "three_white_soldiers",
        "Tres soldados blancos",
        PatternDirection.BULLISH,
        "Tres cierres compradores progresivos confirman control alcista.",
        3,
        context_confirmed=down_before_3,
        geometry_bonus=10,
    )
    add(
        three_bearish
        and float(third["close"]) > float(previous["close"]) > float(last["close"])
        and _opens_inside_previous_body(previous, third)
        and _opens_inside_previous_body(last, previous),
        "three_black_crows",
        "Tres soldados negros",
        PatternDirection.BEARISH,
        "Tres cierres vendedores progresivos confirman control bajista.",
        3,
        context_confirmed=up_before_3,
        geometry_bonus=10,
    )

    tolerance = max(atr * settings.tweezer_atr_tolerance, 1e-12)
    add(
        previous_bearish
        and last_bullish
        and abs(float(previous["low"]) - float(last["low"])) <= tolerance,
        "tweezer_bottom",
        "Suelo de pinzas",
        PatternDirection.BULLISH,
        "Dos mínimos equivalentes muestran defensa de soporte.",
        2,
        context_confirmed=down_before_2,
        geometry_bonus=5,
    )
    add(
        previous_bullish
        and last_bearish
        and abs(float(previous["high"]) - float(last["high"])) <= tolerance,
        "tweezer_top",
        "Techo de pinzas",
        PatternDirection.BEARISH,
        "Dos máximos equivalentes muestran defensa de resistencia.",
        2,
        context_confirmed=up_before_2,
        geometry_bonus=5,
    )

    return sorted(matches, key=lambda item: item.strength, reverse=True)


def _body(row) -> float:
    return abs(float(row["close"]) - float(row["open"]))


def _range(row) -> float:
    return max(float(row["high"]) - float(row["low"]), 1e-12)


def _body_ratio(row) -> float:
    return _body(row) / _range(row)


def _body_low(row) -> float:
    return min(float(row["open"]), float(row["close"]))


def _body_high(row) -> float:
    return max(float(row["open"]), float(row["close"]))


def _body_midpoint(row) -> float:
    return (_body_low(row) + _body_high(row)) / 2


def _bullish(row) -> bool:
    return float(row["close"]) > float(row["open"])


def _bearish(row) -> bool:
    return float(row["close"]) < float(row["open"])


def _hammer_shape(row, settings: CandlestickPatternSettings) -> bool:
    body = max(_body(row), _range(row) * 0.02)
    lower = _body_low(row) - float(row["low"])
    upper = float(row["high"]) - _body_high(row)
    return (
        _body_ratio(row) <= settings.small_body_ratio
        and lower >= body * settings.minimum_wick_body_ratio
        and upper <= body * settings.maximum_opposite_wick_body_ratio
    )


def _inverted_hammer_shape(row, settings: CandlestickPatternSettings) -> bool:
    body = max(_body(row), _range(row) * 0.02)
    lower = _body_low(row) - float(row["low"])
    upper = float(row["high"]) - _body_high(row)
    return (
        _body_ratio(row) <= settings.small_body_ratio
        and upper >= body * settings.minimum_wick_body_ratio
        and lower <= body * settings.maximum_opposite_wick_body_ratio
    )


def _opens_inside_previous_body(current, previous) -> bool:
    return _body_low(previous) <= float(current["open"]) <= _body_high(previous)


def _trend_is(
    frame: pd.DataFrame,
    pattern_start: int,
    settings: CandlestickPatternSettings,
    *,
    direction: PatternDirection,
) -> bool:
    start = pattern_start - settings.trend_lookback
    if start < 0 or pattern_start <= start:
        return False
    first = float(frame.iloc[start]["close"])
    last = float(frame.iloc[pattern_start - 1]["close"])
    change = (last - first) / max(abs(first), 1e-12)
    if direction == PatternDirection.BULLISH:
        return change >= settings.minimum_trend_change_rate
    return change <= -settings.minimum_trend_change_rate


def _atr(frame: pd.DataFrame, period: int) -> float:
    high = frame["high"].astype(float)
    low = frame["low"].astype(float)
    close = frame["close"].astype(float)
    true_range = pd.concat(
        [
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)
    value = float(true_range.tail(period).mean())
    return max(value, 1e-12)


def _volume_confirmed(frame: pd.DataFrame, period: int) -> bool:
    if len(frame) <= period:
        return False
    average = float(frame["volume"].astype(float).iloc[-period - 1 : -1].mean())
    return average > 0 and float(frame.iloc[-1]["volume"]) >= average
