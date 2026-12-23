from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite

import pandas as pd

from local_trading_assistant.analysis.models import (
    MarketRegime,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.pattern_performance import (
    PatternEvidenceStatus,
    evaluate_pattern_performance,
)
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import (
    IncompleteMarketDataError,
    StaleMarketDataError,
)
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.strategies.indicators import (
    calculate_professional_indicators,
)
from local_trading_assistant.strategies.candlestick_patterns import (
    PatternDirection,
    detect_candlestick_patterns,
)


class ProfessionalAnalysisEngine:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    def evaluate(
        self,
        primary: pd.DataFrame,
        higher: pd.DataFrame,
        *,
        category: str = "sin_clasificar",
        spread_rate: float = 0,
    ) -> ProfessionalAnalysis:
        professional = self.settings.professional
        minimum = max(
            self.settings.strategy.indicators.ema_slow,
            professional.structure_window + 2,
            professional.bollinger_period + 2,
            professional.volatility_window + 2,
        )
        if len(primary) < minimum or len(higher) < minimum:
            raise IncompleteMarketDataError(
                "No hay suficientes barras para el análisis profesional."
            )
        current = calculate_professional_indicators(
            primary, self.settings.strategy.indicators, professional
        )
        higher_frame = calculate_professional_indicators(
            higher, self.settings.strategy.indicators, professional
        )
        last = current.iloc[-1]
        previous = current.iloc[-2]
        higher_last = higher_frame.iloc[-1]
        timestamp = pd.Timestamp(last["timestamp"]).to_pydatetime()
        timestamp = _as_utc(timestamp)
        timeframe = str(last.get("timeframe", "15m"))
        maximum_age = self.settings.strategy.maximum_data_age_seconds.get(
            timeframe, 7200
        )
        age = (datetime.now(timezone.utc) - timestamp).total_seconds()
        if age < -self.settings.mt5.future_bar_tolerance_seconds:
            raise StaleMarketDataError(
                "Las barras profesionales tienen una hora futura."
            )
        if age > maximum_age:
            raise StaleMarketDataError(
                "Las barras profesionales están atrasadas."
            )

        required = [
            "ema_fast",
            "ema_slow",
            "rsi",
            "macd_histogram",
            "adx",
            "plus_di",
            "minus_di",
            "stochastic_k",
            "stochastic_d",
            "atr_percent",
            "support",
            "resistance",
        ]
        if any(pd.isna(last[item]) for item in required):
            raise IncompleteMarketDataError(
                "Los indicadores profesionales aún no están completos."
            )

        bullish = 0.0
        bearish = 0.0
        bullish_reasons: list[str] = []
        bearish_reasons: list[str] = []
        warnings: list[str] = []
        weights = professional.weights
        regime = _regime(last, current, professional)
        detected_patterns = detect_candlestick_patterns(
            primary, professional.candlestick_patterns
        )
        performance_results = evaluate_pattern_performance(
            primary,
            self.settings.strategy.indicators,
            professional,
        )
        performance_by_key = {
            result.evidence_key: result for result in performance_results
        }
        geometrically_qualified = [
            item
            for item in detected_patterns
            if item.strength >= professional.candlestick_patterns.minimum_strength
        ]
        qualified_patterns = [
            item
            for item in geometrically_qualified
            if (
                not professional.pattern_performance.enabled
                or (
                    performance_by_key.get(
                        (item.code, item.direction.value, regime.value)
                    )
                    is not None
                    and performance_by_key[
                        (item.code, item.direction.value, regime.value)
                    ].status
                    == PatternEvidenceStatus.SUPPORTED
                )
            )
        ]
        bullish_patterns = [
            item
            for item in qualified_patterns
            if item.direction == PatternDirection.BULLISH
        ]
        bearish_patterns = [
            item
            for item in qualified_patterns
            if item.direction == PatternDirection.BEARISH
        ]

        def score(
            bull_condition: bool,
            bear_condition: bool,
            points: float,
            bull_reason: str,
            bear_reason: str,
        ) -> None:
            nonlocal bullish, bearish
            if bull_condition:
                bullish += points
                bullish_reasons.append(bull_reason)
            if bear_condition:
                bearish += points
                bearish_reasons.append(bear_reason)

        score(
            last["ema_fast"] > last["ema_slow"] and last["ema_slope_5"] > 0,
            last["ema_fast"] < last["ema_slow"] and last["ema_slope_5"] < 0,
            weights.trend,
            "Tendencia primaria alcista y pendiente positiva",
            "Tendencia primaria bajista y pendiente negativa",
        )
        score(
            50 <= last["rsi"] <= 70
            and last["macd_histogram"] > 0
            and last["macd_histogram"] > previous["macd_histogram"],
            30 <= last["rsi"] <= 50
            and last["macd_histogram"] < 0
            and last["macd_histogram"] < previous["macd_histogram"],
            weights.momentum,
            "RSI y MACD confirman momentum alcista",
            "RSI y MACD confirman momentum bajista",
        )
        score(
            last["adx"] >= professional.adx_trend_threshold
            and last["plus_di"] > last["minus_di"],
            last["adx"] >= professional.adx_trend_threshold
            and last["minus_di"] > last["plus_di"],
            weights.trend_strength,
            "ADX confirma fuerza compradora",
            "ADX confirma fuerza vendedora",
        )
        score(
            higher_last["ema_fast"] > higher_last["ema_slow"]
            and higher_last["macd_histogram"] > 0,
            higher_last["ema_fast"] < higher_last["ema_slow"]
            and higher_last["macd_histogram"] < 0,
            weights.higher_timeframe,
            "La temporalidad de una hora confirma el escenario alcista",
            "La temporalidad de una hora confirma el escenario bajista",
        )
        score(
            last["close"] > last["resistance"],
            last["close"] < last["support"],
            weights.market_structure,
            "Ruptura confirmada de resistencia reciente",
            "Ruptura confirmada de soporte reciente",
        )
        score(
            last["stochastic_k"] > last["stochastic_d"]
            and last["stochastic_k"] < 80,
            last["stochastic_k"] < last["stochastic_d"]
            and last["stochastic_k"] > 20,
            weights.stochastic,
            "Estocástico ascendente sin sobrecompra extrema",
            "Estocástico descendente sin sobreventa extrema",
        )
        participation = last["volume_ratio"] >= 1
        score(
            participation and last["close"] > last["open"],
            participation and last["close"] < last["open"],
            weights.participation,
            "Participación superior al promedio en vela alcista",
            "Participación superior al promedio en vela bajista",
        )
        score(
            bool(bullish_patterns),
            bool(bearish_patterns),
            weights.candle_confirmation,
            "Patrón alcista confirmado: "
            + ", ".join(item.name for item in bullish_patterns[:3]),
            "Patrón bajista confirmado: "
            + ", ".join(item.name for item in bearish_patterns[:3]),
        )
        if detected_patterns and not geometrically_qualified:
            warnings.append(
                "Se detectó una forma de vela, pero no alcanzó la fuerza mínima."
            )
        elif geometrically_qualified and not qualified_patterns:
            warnings.append(
                "Patrón detectado sin evidencia histórica suficiente o positiva "
                f"en el régimen {regime.value}; no suma puntos."
            )
        if bullish_patterns and bearish_patterns:
            warnings.append(
                "Existen patrones de vela contradictorios; se exige mayor confluencia."
            )

        quality = 100.0
        if len(primary) < minimum * 2:
            quality -= 10
            warnings.append("Historial apenas suficiente para estimación")
        if spread_rate > self.settings.risk.maximum_spread_rate:
            quality -= 35
            warnings.append("Spread superior al límite de riesgo")
        if last["high"] - last["low"] > (
            last["atr"]
            * self.settings.strategy.abnormal_candle_atr_multiple
        ):
            quality -= 25
            warnings.append("Última vela anormalmente grande")
        if last["volume_ratio"] < self.settings.strategy.minimum_volume_ratio:
            quality -= 15
            warnings.append("Participación o tick-volume demasiado bajo")
        if regime == MarketRegime.HIGH_VOLATILITY:
            quality -= 15
            warnings.append("Volatilidad muy superior a su régimen reciente")
        quality = max(0.0, quality)

        edge = bullish - bearish
        if (
            quality >= professional.minimum_quality_score
            and bullish >= professional.signal_threshold
            and edge >= professional.minimum_directional_edge
        ):
            action = SignalAction.BUY
            reasons = bullish_reasons
        elif (
            quality >= professional.minimum_quality_score
            and bearish >= professional.signal_threshold
            and -edge >= professional.minimum_directional_edge
        ):
            action = SignalAction.SELL
            reasons = bearish_reasons
        else:
            action = SignalAction.HOLD
            reasons = (
                bullish_reasons if bullish >= bearish else bearish_reasons
            )
            warnings.append(
                "No existe ventaja direccional suficiente para operar"
            )

        confidence = (
            max(bullish, bearish) / 100
            * quality
            / 100
            * min(1.0, abs(edge) / max(professional.minimum_directional_edge, 1))
        )
        symbol = str(last.get("symbol", "UNKNOWN"))
        return ProfessionalAnalysis(
            symbol=symbol,
            category=category,
            timeframe=timeframe,
            timestamp=timestamp,
            price=float(last["close"]),
            action=action,
            bullish_score=bullish,
            bearish_score=bearish,
            quality_score=quality,
            confidence=max(0.0, min(1.0, confidence)),
            regime=regime,
            statistics={
                "return_1": _finite(last["return_1"]),
                "return_5": _finite(last["return_5"]),
                "return_20": _finite(last["return_20"]),
                "realized_volatility_20": _finite(
                    last["realized_volatility"]
                ),
                "atr_percent": _finite(last["atr_percent"]),
                "distance_to_support": _finite(
                    (last["close"] - last["support"]) / last["close"]
                ),
                "distance_to_resistance": _finite(
                    (last["resistance"] - last["close"]) / last["close"]
                ),
                "spread_rate": spread_rate,
            },
            indicators={
                key: _finite(last[key])
                for key in (
                    "ema_fast",
                    "ema_slow",
                    "rsi",
                    "macd_histogram",
                    "adx",
                    "plus_di",
                    "minus_di",
                    "stochastic_k",
                    "stochastic_d",
                    "bollinger_upper",
                    "bollinger_middle",
                    "bollinger_lower",
                    "atr",
                    "volume_ratio",
                    "support",
                    "resistance",
                )
            },
            patterns=[
                {
                    "code": item.code,
                    "name": item.name,
                    "direction": item.direction.value,
                    "strength": item.strength,
                    "explanation": item.explanation,
                    "bars": item.bars,
                }
                for item in detected_patterns
            ],
            pattern_performance=[
                {
                    "pattern_code": item.pattern_code,
                    "pattern_name": item.pattern_name,
                    "direction": item.direction.value,
                    "regime": item.regime,
                    "horizon_bars": item.horizon_bars,
                    "samples": item.samples,
                    "wins": item.wins,
                    "win_rate": item.win_rate,
                    "average_net_return": item.average_net_return,
                    "average_win": item.average_win,
                    "average_loss": item.average_loss,
                    "status": item.status.value,
                }
                for item in performance_results
            ],
            reasons=reasons,
            warnings=warnings,
            execution_eligible=bool(
                action == SignalAction.BUY
                and symbol == self.settings.mt5.symbol
                and quality >= professional.minimum_quality_score
            ),
        )

    @staticmethod
    def to_signal(analysis: ProfessionalAnalysis) -> TradingSignal:
        directional_score = (
            analysis.bullish_score
            if analysis.action == SignalAction.BUY
            else analysis.bearish_score
        )
        return TradingSignal(
            symbol=analysis.symbol,
            timeframe=analysis.timeframe,
            action=analysis.action,
            score=directional_score,
            observed_price=analysis.price,
            timestamp=analysis.timestamp,
            indicators=analysis.indicators,
            reasons_for=analysis.reasons,
            reasons_against=analysis.warnings,
            confidence=analysis.confidence,
            source="professional_multi_factor",
            metadata={
                "regime": analysis.regime.value,
                "quality_score": analysis.quality_score,
                "bullish_score": analysis.bullish_score,
                "bearish_score": analysis.bearish_score,
                "statistics": analysis.statistics,
                "patterns": [
                    pattern.model_dump() for pattern in analysis.patterns
                ],
                "pattern_performance": [
                    item.model_dump() for item in analysis.pattern_performance
                ],
                "execution_eligible": analysis.execution_eligible,
                "multi_timeframe": (
                    analysis.multi_timeframe.model_dump(mode="json")
                    if analysis.multi_timeframe is not None
                    else None
                ),
            },
        )


def _regime(last, frame, settings) -> MarketRegime:
    median_atr = frame["atr_percent"].rolling(
        settings.volatility_window
    ).median().iloc[-1]
    if (
        pd.notna(median_atr)
        and median_atr > 0
        and last["atr_percent"] > median_atr * settings.high_volatility_multiple
    ):
        return MarketRegime.HIGH_VOLATILITY
    if last["adx"] >= settings.adx_trend_threshold:
        if last["plus_di"] > last["minus_di"] and last["ema_fast"] > last["ema_slow"]:
            return MarketRegime.TREND_UP
        if last["minus_di"] > last["plus_di"] and last["ema_fast"] < last["ema_slow"]:
            return MarketRegime.TREND_DOWN
    if last["adx"] < 20:
        return MarketRegime.RANGE
    return MarketRegime.TRANSITION


def _finite(value) -> float | None:
    converted = float(value)
    return converted if isfinite(converted) else None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
