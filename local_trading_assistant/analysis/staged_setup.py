from __future__ import annotations

from datetime import datetime, timedelta, timezone

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.repositories import (
    Mt5StagedLongSetupRepository,
)


class Mt5StagedLongSetupService:
    """Persists a top-down long setup without bypassing execution gates."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5StagedLongSetupRepository(session_factory)

    def process(
        self,
        report,
        *,
        allow_trigger: bool,
        now: datetime | None = None,
    ) -> dict:
        configured = self.settings.professional.multi_timeframe
        if not (
            configured.enabled
            and configured.staged_confirmation_enabled
        ):
            return {"enabled": False}
        now = _as_utc(now or datetime.now(timezone.utc))
        armed = 0
        triggered = 0
        expired = 0
        cancelled = 0
        triggered_symbols: list[str] = []

        for index, analysis in enumerate(report.analyses):
            context = analysis.multi_timeframe
            if context is None:
                continue
            active = self.repository.active(analysis.symbol)
            context_ready = _context_ready(context)

            if active is not None and not context_ready:
                if self.repository.finish(
                    active["setup_key"],
                    status="CANCELLED",
                    reason="D1/H4 o H1 invalidaron el contexto alcista.",
                ):
                    cancelled += 1
                active = None
            if (
                active is not None
                and now > _as_utc(active["expires_at"])
            ):
                if self.repository.finish(
                    active["setup_key"],
                    status="EXPIRED",
                    reason="M5 no activó una entrada dentro de la ventana.",
                ):
                    expired += 1
                active = None

            if (
                active is None
                and context_ready
                and context.fifteen_minute_confirmation
            ):
                confirmation_timestamp = _as_utc(
                    context.fifteen_minute_timestamp
                    or analysis.timestamp
                )
                expires_at = confirmation_timestamp + timedelta(
                    minutes=15
                    * (configured.staged_confirmation_valid_bars + 1)
                )
                setup_key = (
                    f"{analysis.symbol}|15m|"
                    f"{confirmation_timestamp.isoformat()}"
                )
                if now <= expires_at and self.repository.arm_if_missing(
                    {
                        "setup_key": setup_key,
                        "symbol": analysis.symbol,
                        "confirmation_timestamp": confirmation_timestamp,
                        "status": "ARMED",
                        "armed_at": now,
                        "expires_at": expires_at,
                        "context": _context_snapshot(context),
                        "created_at": now,
                        "updated_at": now,
                    }
                ):
                    armed += 1
                active = self.repository.active(analysis.symbol)

            if not (
                active is not None
                and allow_trigger
                and context_ready
                and context.five_minute_entry
                and _score_ready(analysis, self.settings)
            ):
                continue
            trigger_timestamp = _as_utc(
                context.five_minute_timestamp or now
            )
            if not self.repository.trigger(
                active["setup_key"],
                trigger_timestamp=trigger_timestamp,
                triggered_at=now,
            ):
                continue
            triggered += 1
            triggered_symbols.append(analysis.symbol)
            report.analyses[index] = analysis.model_copy(
                update={
                    "action": SignalAction.BUY,
                    "execution_eligible": True,
                    "reasons": [
                        *analysis.reasons,
                        (
                            "Setup secuencial aprobado: M15 confirmó antes y "
                            "M5 activó la entrada dentro de la ventana."
                        ),
                    ],
                    "warnings": [
                        warning
                        for warning in analysis.warnings
                        if not _obsolete_gate_warning(warning)
                    ],
                }
            )

        summary = self.repository.summary()
        active_rows = [
            item
            for item in self.repository.recent(50)
            if item["status"] == "ARMED"
        ]
        return {
            "enabled": True,
            "armed_this_cycle": armed,
            "triggered_this_cycle": triggered,
            "expired_this_cycle": expired,
            "cancelled_this_cycle": cancelled,
            "triggered_symbols": triggered_symbols,
            "confirmation_valid_bars": (
                configured.staged_confirmation_valid_bars
            ),
            "active_setups": [
                {
                    "symbol": item["symbol"],
                    "confirmation_timestamp": _as_utc(
                        item["confirmation_timestamp"]
                    ).isoformat(),
                    "expires_at": _as_utc(item["expires_at"]).isoformat(),
                    "status": item["status"],
                }
                for item in active_rows
            ],
            **summary,
        }


def _context_ready(context) -> bool:
    return bool(
        context.zone_bias != "SUPPLY"
        and context.higher_timeframe_bias != "BEARISH"
        and context.hourly_structure == "BULLISH"
    )


def _score_ready(analysis, settings: AppSettings) -> bool:
    return bool(
        analysis.action != SignalAction.SELL
        and analysis.bullish_score
        >= settings.mt5_automatic.minimum_signal_score
        and analysis.quality_score
        >= settings.mt5_automatic.minimum_quality_score
        and analysis.bullish_score - analysis.bearish_score
        >= settings.professional.minimum_directional_edge
    )


def _context_snapshot(context) -> dict:
    return {
        "zone_bias": context.zone_bias,
        "higher_timeframe_bias": context.higher_timeframe_bias,
        "hourly_structure": context.hourly_structure,
        "fifteen_minute_timestamp": (
            _as_utc(context.fifteen_minute_timestamp).isoformat()
            if context.fifteen_minute_timestamp
            else None
        ),
    }


def _obsolete_gate_warning(warning: str) -> bool:
    return (
        warning.startswith("Compra bloqueada: la secuencia")
        or warning.startswith("M15 todavía no confirmó")
        or warning.startswith("M5 todavía no activó")
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
