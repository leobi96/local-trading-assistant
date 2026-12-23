from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from local_trading_assistant.analysis.models import ProfessionalAnalysis
from local_trading_assistant.analysis.multi_timeframe import (
    MultiTimeframeAnalyzer,
)
from local_trading_assistant.analysis.professional_engine import (
    ProfessionalAnalysisEngine,
)
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.market_data.time_integrity import (
    select_closed_candles,
)
from local_trading_assistant.mt5.client import Mt5ReadOnlyClient
from local_trading_assistant.mt5.market_universe import (
    Mt5MarketUniverseService,
)
from local_trading_assistant.storage.repositories import (
    PatternPerformanceRepository,
    SignalRepository,
)


@dataclass
class ProfessionalScanReport:
    analyses: list[ProfessionalAnalysis] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    candles: dict[str, pd.DataFrame] = field(default_factory=dict)
    timeframe_candles: dict[str, dict[str, pd.DataFrame]] = field(
        default_factory=dict
    )
    time_integrity: dict = field(default_factory=dict)
    market_universe: dict = field(default_factory=dict)


class Mt5ProfessionalScanner:
    def __init__(self, settings: AppSettings, session_factory=None) -> None:
        self.settings = settings
        self.session_factory = session_factory

    def scan(self) -> ProfessionalScanReport:
        report = ProfessionalScanReport()
        client = Mt5ReadOnlyClient(self.settings.mt5)
        engine = ProfessionalAnalysisEngine(self.settings)
        multi_timeframe = MultiTimeframeAnalyzer(
            self.settings.professional.multi_timeframe
        )
        try:
            snapshot = client.connect()
            report.market_universe = Mt5MarketUniverseService(
                self.settings
            ).select(
                client,
                account_equity=snapshot.account.equity,
            )
            data = MarketDataService(client)
            watchlist = report.market_universe.get("watchlist") or {}
            if not watchlist:
                report.errors["UNIVERSO_MT5"] = (
                    "Ningún mercado pasó las validaciones de capital, spread "
                    "y estado negociable."
                )
            for category, symbols in watchlist.items():
                for symbol in symbols:
                    try:
                        ticker = client.fetch_ticker(symbol)
                        primary = self._closed(
                            data.download_candles(
                                symbol, "15m", self.settings.candle_limit
                            ),
                            "15m",
                        )
                        higher = self._closed(
                            data.download_candles(
                                symbol, "1h", self.settings.candle_limit
                            ),
                            "1h",
                        )
                        if self.settings.professional.multi_timeframe.enabled:
                            five = self._closed(
                                data.download_candles(
                                    symbol,
                                    "5m",
                                    self.settings.candle_limit,
                                ),
                                "5m",
                            )
                            four_hour = self._closed(
                                data.download_candles(
                                    symbol,
                                    "4h",
                                    self.settings.candle_limit,
                                ),
                                "4h",
                            )
                            daily = self._closed(
                                data.download_candles(
                                    symbol,
                                    "1d",
                                    self.settings.candle_limit,
                                ),
                                "1d",
                            )
                        spread = (
                            (ticker["ask"] - ticker["bid"])
                            / ((ticker["ask"] + ticker["bid"]) / 2)
                        )
                        analysis = engine.evaluate(
                            primary,
                            higher,
                            category=category,
                            spread_rate=spread,
                        )
                        if self.settings.professional.multi_timeframe.enabled:
                            context = multi_timeframe.evaluate(
                                daily,
                                four_hour,
                                higher,
                                primary,
                                five,
                            )
                            analysis = apply_multi_timeframe_gate(
                                analysis,
                                context,
                                require_for_buy=(
                                    self.settings.professional.multi_timeframe
                                    .require_for_automatic_buy
                                ),
                            )
                        report.analyses.append(analysis)
                        if self.session_factory is not None:
                            SignalRepository(self.session_factory).save(
                                engine.to_signal(analysis)
                            )
                            PatternPerformanceRepository(
                                self.session_factory
                            ).upsert_analysis(analysis)
                        report.candles[symbol] = primary
                        report.timeframe_candles[symbol] = {
                            "15m": primary,
                            "1h": higher,
                        }
                        if self.settings.professional.multi_timeframe.enabled:
                            report.timeframe_candles[symbol].update(
                                {
                                    "5m": five,
                                    "4h": four_hour,
                                    "1d": daily,
                                }
                            )
                    except Exception as exc:
                        report.errors[symbol] = str(exc)
        finally:
            report.time_integrity = client.clock_snapshot()
            if report.candles:
                latest = max(
                    pd.Timestamp(frame.iloc[-1]["timestamp"])
                    for frame in report.candles.values()
                )
                report.time_integrity["latest_closed_candle_utc"] = (
                    latest.isoformat()
                )
            client.close()
        report.analyses.sort(
            key=lambda item: (
                max(item.bullish_score, item.bearish_score)
                * item.quality_score
            ),
            reverse=True,
        )
        return report

    def _closed(
        self, frame: pd.DataFrame, timeframe: str
    ) -> pd.DataFrame:
        return select_closed_candles(
            frame,
            timeframe,
            maximum_age_seconds=(
                self.settings.strategy.maximum_data_age_seconds[timeframe]
            ),
            future_tolerance_seconds=(
                self.settings.mt5.future_bar_tolerance_seconds
            ),
        )


def apply_multi_timeframe_gate(
    analysis: ProfessionalAnalysis,
    context,
    *,
    require_for_buy: bool,
) -> ProfessionalAnalysis:
    updates = {"multi_timeframe": context}
    if (
        analysis.action == SignalAction.BUY
        and require_for_buy
        and not context.long_ready
    ):
        updates.update(
            {
                "action": SignalAction.HOLD,
                "execution_eligible": False,
                "warnings": [
                    *analysis.warnings,
                    (
                        "Compra bloqueada: la secuencia "
                        "D1/H4 → H1 → M15 → M5 aún no está alineada."
                    ),
                    *context.warnings,
                ],
            }
        )
    elif context.long_ready:
        updates["reasons"] = [
            *analysis.reasons,
            *context.reasons,
        ]
    return analysis.model_copy(update=updates)
