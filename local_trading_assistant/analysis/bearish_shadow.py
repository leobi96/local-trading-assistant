from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.repositories import (
    Mt5BearishShadowOpportunityRepository,
)


class Mt5BearishShadowEvaluationService:
    """Studies hypothetical bearish outcomes without creating short orders."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5BearishShadowOpportunityRepository(
            session_factory
        )

    def process(self, report, *, now: datetime | None = None) -> dict:
        configured = self.settings.mt5_bearish_shadow
        if not configured.enabled:
            return {"enabled": False}
        now = now or datetime.now(timezone.utc)
        resolved = self._resolve_pending(report.candles, now)
        recorded = self._record_candidates(report, now)
        return {
            "enabled": True,
            "observational_only": True,
            "short_orders_enabled": False,
            "recorded_this_cycle": recorded,
            "resolved_this_cycle": resolved,
            "horizon_bars": configured.horizon_bars,
            "estimated_cost_rate": (
                configured.estimated_round_trip_cost_rate
            ),
            **self.repository.summary(
                minimum_samples=configured.minimum_resolved_samples
            ),
        }

    def _record_candidates(self, report, now: datetime) -> int:
        configured = self.settings.mt5_bearish_shadow
        candidates = [
            analysis
            for analysis in report.analyses
            if analysis.action != SignalAction.BUY
            and analysis.bearish_score
            >= configured.minimum_bearish_score
            and analysis.quality_score
            >= configured.minimum_quality_score
        ]
        candidates.sort(
            key=lambda item: (
                item.bearish_score * item.quality_score,
                item.confidence,
            ),
            reverse=True,
        )
        inserted = 0
        for analysis in candidates[
            : configured.maximum_candidates_per_cycle
        ]:
            timestamp = _as_utc(analysis.timestamp)
            key = (
                f"BEARISH|{analysis.symbol}|{analysis.timeframe}|"
                f"{timestamp.isoformat()}|{configured.horizon_bars}"
            )
            reasons = [
                *analysis.reasons[:4],
                *analysis.warnings[:4],
            ]
            if self.repository.add_if_missing(
                {
                    "shadow_key": key,
                    "symbol": analysis.symbol,
                    "timeframe": analysis.timeframe,
                    "signal_timestamp": timestamp,
                    "entry_price": analysis.price,
                    "bullish_score": analysis.bullish_score,
                    "bearish_score": analysis.bearish_score,
                    "quality_score": analysis.quality_score,
                    "regime": analysis.regime.value,
                    "reasons": reasons,
                    "horizon_bars": configured.horizon_bars,
                    "estimated_cost_rate": (
                        configured.estimated_round_trip_cost_rate
                    ),
                    "status": "PENDING",
                    "created_at": now,
                }
            ):
                inserted += 1
        return inserted

    def _resolve_pending(
        self,
        candles: dict[str, pd.DataFrame],
        now: datetime,
    ) -> int:
        resolved = 0
        for opportunity in self.repository.pending():
            frame = candles.get(opportunity["symbol"])
            if frame is None or frame.empty:
                continue
            timestamps = pd.to_datetime(frame["timestamp"], utc=True)
            signal_timestamp = pd.Timestamp(
                _as_utc(opportunity["signal_timestamp"])
            )
            future = (
                frame.loc[timestamps > signal_timestamp]
                .sort_values("timestamp")
                .drop_duplicates("timestamp")
            )
            horizon = opportunity["horizon_bars"]
            if len(future) < horizon:
                continue
            observed = future.iloc[:horizon]
            exit_bar = observed.iloc[-1]
            entry = float(opportunity["entry_price"])
            exit_price = float(exit_bar["close"])
            denominator = max(abs(entry), 1e-12)
            gross_return = (entry - exit_price) / denominator
            net_return = gross_return - float(
                opportunity["estimated_cost_rate"]
            )
            favorable_excursion = (
                entry - float(observed["low"].min())
            ) / denominator
            adverse_excursion = (
                entry - float(observed["high"].max())
            ) / denominator
            if self.repository.resolve(
                opportunity["shadow_key"],
                exit_timestamp=_timestamp_as_utc(exit_bar["timestamp"]),
                exit_price=exit_price,
                gross_return=gross_return,
                net_return=net_return,
                maximum_favorable_excursion=favorable_excursion,
                maximum_adverse_excursion=adverse_excursion,
                resolved_at=now,
            ):
                resolved += 1
        return resolved


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _timestamp_as_utc(value) -> datetime:
    parsed = pd.Timestamp(value)
    if parsed.tzinfo is None:
        parsed = parsed.tz_localize("UTC")
    else:
        parsed = parsed.tz_convert("UTC")
    return parsed.to_pydatetime()
