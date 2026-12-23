from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.storage.repositories import (
    Mt5StagedLongSetupRepository,
    Mt5StagedWindowComparisonRepository,
)


class Mt5StagedWindowComparisonService:
    """Compares M5 trigger windows without changing the live demo rule."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.setups = Mt5StagedLongSetupRepository(session_factory)
        self.comparisons = Mt5StagedWindowComparisonRepository(
            session_factory
        )

    def process(self, report, *, now: datetime | None = None) -> dict:
        configured = self.settings.professional.multi_timeframe
        if not (
            configured.enabled
            and configured.staged_confirmation_enabled
        ):
            return {"enabled": False}
        now = _as_utc(now or datetime.now(timezone.utc))
        baseline = configured.staged_confirmation_valid_bars
        comparison = configured.staged_comparison_window_bars
        inserted = self._register_comparable_setups(
            report,
            baseline=baseline,
            comparison=comparison,
            now=now,
        )
        resolved = self._resolve_pending(report, now)
        return {
            "enabled": True,
            "observational_only": True,
            "execution_window_unchanged": True,
            "baseline_window_bars": baseline,
            "comparison_window_bars": comparison,
            "recorded_this_cycle": inserted,
            "resolved_this_cycle": resolved,
            **self.comparisons.summary(),
        }

    def _register_comparable_setups(
        self,
        report,
        *,
        baseline: int,
        comparison: int,
        now: datetime,
    ) -> int:
        inserted = 0
        for setup in self.setups.recent(500):
            frame = _frame_for(report, setup["symbol"])
            if frame is None or frame.empty:
                continue
            confirmation = _as_utc(setup["confirmation_timestamp"])
            earliest = _timestamp_as_utc(frame.iloc[0]["timestamp"])
            if confirmation < earliest:
                continue
            if self.comparisons.add_if_missing(
                {
                    "setup_key": setup["setup_key"],
                    "symbol": setup["symbol"],
                    "confirmation_timestamp": confirmation,
                    "baseline_window_bars": baseline,
                    "comparison_window_bars": comparison,
                    "status": "PENDING",
                    "created_at": now,
                }
            ):
                inserted += 1
        return inserted

    def _resolve_pending(self, report, now: datetime) -> int:
        resolved = 0
        lookback = (
            self.settings.professional.multi_timeframe
            .entry_breakout_bars
        )
        for item in self.comparisons.pending():
            frame = _frame_for(report, item["symbol"])
            if frame is None or len(frame) <= lookback:
                continue
            confirmation_close = _as_utc(
                item["confirmation_timestamp"]
            ) + timedelta(minutes=15)
            comparison_end = confirmation_close + timedelta(
                minutes=15 * item["comparison_window_bars"]
            )
            latest_close = _timestamp_as_utc(
                frame.iloc[-1]["timestamp"]
            ) + timedelta(minutes=5)
            if latest_close < comparison_end:
                continue
            baseline_end = confirmation_close + timedelta(
                minutes=15 * item["baseline_window_bars"]
            )
            trigger_closes = _breakout_closes(
                frame,
                lookback=lookback,
                after=confirmation_close,
                through=comparison_end,
            )
            baseline_triggered = any(
                timestamp <= baseline_end for timestamp in trigger_closes
            )
            comparison_triggered = bool(trigger_closes)
            if self.comparisons.resolve(
                item["setup_key"],
                baseline_triggered=baseline_triggered,
                comparison_triggered=comparison_triggered,
                resolved_at=now,
            ):
                resolved += 1
        return resolved


def _breakout_closes(
    frame: pd.DataFrame,
    *,
    lookback: int,
    after: datetime,
    through: datetime,
) -> list[datetime]:
    ordered = (
        frame.sort_values("timestamp")
        .drop_duplicates("timestamp")
        .reset_index(drop=True)
    )
    timestamps = pd.to_datetime(ordered["timestamp"], utc=True)
    results: list[datetime] = []
    for index in range(lookback, len(ordered)):
        bar = ordered.iloc[index]
        close_time = _timestamp_as_utc(timestamps.iloc[index]) + timedelta(
            minutes=5
        )
        if close_time <= after or close_time > through:
            continue
        previous_high = float(
            ordered.iloc[index - lookback : index]["high"].max()
        )
        if (
            float(bar["close"]) > previous_high
            and float(bar["close"]) > float(bar["open"])
        ):
            results.append(close_time)
    return results


def _frame_for(report, symbol: str) -> pd.DataFrame | None:
    frames = getattr(report, "timeframe_candles", {}).get(symbol, {})
    return frames.get("5m")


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
