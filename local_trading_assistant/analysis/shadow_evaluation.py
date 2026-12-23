from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


class Mt5ShadowEvaluationService:
    """Measures rejected long candidates without creating orders."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5ShadowOpportunityRepository(session_factory)

    def process(
        self,
        report,
        *,
        capital_eligibility: dict | None = None,
        now: datetime | None = None,
    ) -> dict:
        configured = self.settings.mt5_shadow
        if not configured.enabled:
            return {"enabled": False}
        now = now or datetime.now(timezone.utc)
        resolved = self._resolve_pending(report.candles, now)
        recorded = self._record_candidates(
            report,
            capital_eligibility=capital_eligibility or {},
            now=now,
        )
        return {
            "enabled": True,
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

    def _record_candidates(
        self,
        report,
        *,
        capital_eligibility: dict,
        now: datetime,
    ) -> int:
        configured = self.settings.mt5_shadow
        candidates = []
        for analysis in report.analyses:
            if analysis.action == SignalAction.SELL:
                continue
            if analysis.bullish_score < configured.minimum_bullish_score:
                continue
            if analysis.quality_score < configured.minimum_quality_score:
                continue
            blockers = _candidate_blockers(
                analysis,
                capital_eligibility.get(analysis.symbol),
            )
            if not blockers:
                continue
            candidates.append((analysis, blockers))
        candidates.sort(
            key=lambda item: (
                item[0].bullish_score * item[0].quality_score,
                item[0].confidence,
            ),
            reverse=True,
        )
        inserted = 0
        for analysis, blockers in candidates[
            : configured.maximum_candidates_per_cycle
        ]:
            timestamp = _as_utc(analysis.timestamp)
            key = (
                f"{analysis.symbol}|{analysis.timeframe}|"
                f"{timestamp.isoformat()}|{configured.horizon_bars}"
            )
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
                    "blockers": blockers,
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
            gross_return = (exit_price - entry) / max(abs(entry), 1e-12)
            net_return = gross_return - float(
                opportunity["estimated_cost_rate"]
            )
            favorable_excursion = (
                float(observed["high"].max()) - entry
            ) / max(abs(entry), 1e-12)
            adverse_excursion = (
                float(observed["low"].min()) - entry
            ) / max(abs(entry), 1e-12)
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


def _candidate_blockers(analysis, capital_status) -> list[str]:
    blockers: list[str] = []
    if analysis.action != SignalAction.BUY:
        blockers.append("La señal técnica quedó en HOLD.")
    context = analysis.multi_timeframe
    if context is not None and not context.long_ready:
        if context.zone_bias == "SUPPLY":
            blockers.append("D1/H4 sitúan el precio cerca de oferta.")
        if context.higher_timeframe_bias == "BEARISH":
            blockers.append("D1/H4 conservan sesgo bajista.")
        if context.hourly_structure != "BULLISH":
            blockers.append(
                f"La estructura H1 es {context.hourly_structure}."
            )
        if not context.fifteen_minute_confirmation:
            blockers.append("M15 no confirmó la ruptura.")
        if not context.five_minute_entry:
            blockers.append("M5 no activó la entrada.")
    affordable = _capital_value(capital_status, "affordable")
    if affordable is False:
        blockers.append("El lote mínimo no cabe en el capital permitido.")
    return blockers


def _capital_value(status, name: str):
    if status is None:
        return None
    if isinstance(status, dict):
        return status.get(name)
    return getattr(status, name, None)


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
