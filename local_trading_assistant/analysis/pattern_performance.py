from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from local_trading_assistant.config.settings import (
    IndicatorSettings,
    ProfessionalAnalysisSettings,
)
from local_trading_assistant.strategies.candlestick_patterns import (
    PatternDirection,
    detect_candlestick_patterns,
)
from local_trading_assistant.strategies.indicators import (
    calculate_professional_indicators,
)


class PatternEvidenceStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    INSUFFICIENT = "INSUFFICIENT"
    WEAK = "WEAK"


@dataclass(frozen=True)
class PatternPerformance:
    symbol: str
    timeframe: str
    pattern_code: str
    pattern_name: str
    direction: PatternDirection
    regime: str
    horizon_bars: int
    samples: int
    wins: int
    win_rate: float
    average_net_return: float
    average_win: float
    average_loss: float
    status: PatternEvidenceStatus

    @property
    def evidence_key(self) -> tuple[str, str, str]:
        return self.pattern_code, self.direction.value, self.regime


def evaluate_pattern_performance(
    frame: pd.DataFrame,
    indicator_settings: IndicatorSettings,
    professional: ProfessionalAnalysisSettings,
) -> list[PatternPerformance]:
    """Evaluate past occurrences only when their complete future horizon is known."""
    performance = professional.pattern_performance
    if not performance.enabled:
        return []
    minimum = max(
        professional.candlestick_patterns.volume_period + 1,
        professional.candlestick_patterns.atr_period + 1,
        professional.candlestick_patterns.trend_lookback + 3,
        professional.adx_period * 2,
        professional.volatility_window + 1,
    )
    if len(frame) < minimum + performance.horizon_bars:
        return []

    data = frame.reset_index(drop=True)
    calculated = calculate_professional_indicators(
        data, indicator_settings, professional
    )
    atr_median = (
        calculated["atr_percent"]
        .shift(1)
        .rolling(professional.volatility_window)
        .median()
    )
    outcomes: dict[tuple[str, str, str, str], list[float]] = defaultdict(list)
    maximum_event_index = len(data) - performance.horizon_bars - 1
    history_window = max(minimum + 5, 60)

    for index in range(minimum - 1, maximum_event_index + 1):
        start = max(0, index - history_window + 1)
        patterns = detect_candlestick_patterns(
            data.iloc[start : index + 1],
            professional.candlestick_patterns,
        )
        if not patterns:
            continue
        entry = float(data.iloc[index]["close"])
        exit_price = float(
            data.iloc[index + performance.horizon_bars]["close"]
        )
        raw_return = (exit_price - entry) / max(abs(entry), 1e-12)
        regime = _historical_regime(
            calculated.iloc[index],
            atr_median.iloc[index],
            professional,
        )
        for pattern in patterns:
            directional_return = (
                raw_return
                if pattern.direction == PatternDirection.BULLISH
                else -raw_return
            )
            net_return = (
                directional_return
                - performance.estimated_round_trip_cost_rate
            )
            outcomes[
                (
                    pattern.code,
                    pattern.name,
                    pattern.direction.value,
                    regime,
                )
            ].append(net_return)

    symbol = str(data.iloc[-1].get("symbol", "UNKNOWN"))
    timeframe = str(data.iloc[-1].get("timeframe", "15m"))
    results: list[PatternPerformance] = []
    for (code, name, direction, regime), values in outcomes.items():
        samples = len(values)
        wins = sum(value > 0 for value in values)
        win_values = [value for value in values if value > 0]
        loss_values = [value for value in values if value <= 0]
        win_rate = wins / samples
        average_net_return = sum(values) / samples
        if samples < performance.minimum_samples:
            status = PatternEvidenceStatus.INSUFFICIENT
        elif (
            win_rate >= performance.minimum_win_rate
            and average_net_return >= performance.minimum_expectancy
        ):
            status = PatternEvidenceStatus.SUPPORTED
        else:
            status = PatternEvidenceStatus.WEAK
        results.append(
            PatternPerformance(
                symbol=symbol,
                timeframe=timeframe,
                pattern_code=code,
                pattern_name=name,
                direction=PatternDirection(direction),
                regime=regime,
                horizon_bars=performance.horizon_bars,
                samples=samples,
                wins=wins,
                win_rate=win_rate,
                average_net_return=average_net_return,
                average_win=(
                    sum(win_values) / len(win_values) if win_values else 0.0
                ),
                average_loss=(
                    sum(loss_values) / len(loss_values) if loss_values else 0.0
                ),
                status=status,
            )
        )
    return sorted(
        results,
        key=lambda item: (
            item.status == PatternEvidenceStatus.SUPPORTED,
            item.samples,
            item.average_net_return,
        ),
        reverse=True,
    )


def _historical_regime(row, median_atr, professional) -> str:
    if (
        pd.notna(median_atr)
        and median_atr > 0
        and row["atr_percent"]
        > median_atr * professional.high_volatility_multiple
    ):
        return "HIGH_VOLATILITY"
    if row["adx"] >= professional.adx_trend_threshold:
        if row["plus_di"] > row["minus_di"] and row["ema_fast"] > row["ema_slow"]:
            return "TREND_UP"
        if row["minus_di"] > row["plus_di"] and row["ema_fast"] < row["ema_slow"]:
            return "TREND_DOWN"
    if row["adx"] < 20:
        return "RANGE"
    return "TRANSITION"
