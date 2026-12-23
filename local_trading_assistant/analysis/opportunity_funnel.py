from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.repositories import (
    Mt5OpportunityFunnelRepository,
)


STAGES = {
    1: "MARKET_LIVE",
    2: "CAPITAL_COMPATIBLE",
    3: "SCORE_READY",
    4: "TOP_DOWN_CONTEXT",
    5: "M15_CONFIRMED",
    6: "M5_TRIGGERED",
    7: "RISK_APPROVED",
    8: "ORDER_SUBMITTED",
}


class Mt5OpportunityFunnelService:
    """Explains how far each unique closed-candle opportunity progressed."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5OpportunityFunnelRepository(session_factory)

    def process(
        self,
        report,
        *,
        capital_eligibility: dict,
        cycle_result: dict,
        staged_setup: dict | None = None,
        now: datetime | None = None,
    ) -> dict:
        configured = self.settings.mt5_opportunity_funnel
        if not configured.enabled:
            return {"enabled": False}
        now = _as_utc(now or datetime.now(timezone.utc))
        availability = _market_availability(
            report,
            self.settings,
            now=now,
        )
        staged_setup = staged_setup or {}
        m15_staged = {
            item["symbol"]
            for item in staged_setup.get("active_setups") or []
        }
        triggered = set(staged_setup.get("triggered_symbols") or [])
        risk_failures = {
            item["symbol"]: item.get("reason") or "RISK_BLOCKED"
            for key in ("blocked_candidates", "skipped_candidates")
            for item in cycle_result.get(key) or []
        }
        submitted_symbol = (
            cycle_result.get("symbol")
            if cycle_result.get("action") == "SUBMITTED"
            else None
        )
        new_m15: list[str] = []
        new_m5: list[str] = []
        advanced = 0
        for analysis in report.analyses:
            stage_rank, blockers, flags = _evaluate_stage(
                analysis,
                capital_eligibility.get(analysis.symbol),
                m15_staged=m15_staged,
                triggered=triggered,
                risk_failure=risk_failures.get(analysis.symbol),
                submitted=analysis.symbol == submitted_symbol,
                cycle_result=cycle_result,
                settings=self.settings,
            )
            timestamp = _as_utc(analysis.timestamp)
            outcome = self.repository.advance(
                {
                    "funnel_key": (
                        f"{analysis.symbol}|{analysis.timeframe}|"
                        f"{timestamp.isoformat()}"
                    ),
                    "symbol": analysis.symbol,
                    "category": analysis.category,
                    "timeframe": analysis.timeframe,
                    "signal_timestamp": timestamp,
                    "observed_at": now,
                    "market_status": "OPEN",
                    "stage": STAGES[stage_rank],
                    "stage_rank": stage_rank,
                    "blockers": blockers,
                    "flags": flags,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            if outcome["advanced"]:
                advanced += 1
                previous = outcome["previous_rank"] or 0
                if previous < 5 <= stage_rank:
                    new_m15.append(analysis.symbol)
                if previous < 6 <= stage_rank:
                    new_m5.append(analysis.symbol)
        local_now = now.astimezone(ZoneInfo(self.settings.timezone))
        start_local = local_now.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        summary = self.repository.summary(
            since=start_local.astimezone(timezone.utc)
        )
        live = sum(
            item["status"] == "OPEN" for item in availability
        )
        total = len(availability)
        return {
            "enabled": True,
            "unique_per_closed_candle": True,
            "recorded_or_advanced_this_cycle": advanced,
            "new_m15_symbols": sorted(set(new_m15)),
            "new_m5_symbols": sorted(set(new_m5)),
            "availability": availability,
            "live_markets": live,
            "total_markets": total,
            "coverage_ratio": live / total if total else 0.0,
            "low_coverage": bool(
                total
                and live / total
                < configured.low_coverage_warning_ratio
            ),
            "daily_local_date": local_now.date().isoformat(),
            **summary,
        }


def _evaluate_stage(
    analysis,
    capital_status,
    *,
    m15_staged: set[str],
    triggered: set[str],
    risk_failure: str | None,
    submitted: bool,
    cycle_result: dict,
    settings: AppSettings,
) -> tuple[int, list[str], dict]:
    blockers: list[str] = []
    flags = {
        "market_live": True,
        "capital_compatible": False,
        "score_ready": False,
        "top_down_context": False,
        "m15_confirmed": False,
        "m5_triggered": False,
        "risk_approved": False,
        "order_submitted": False,
    }
    affordable = _value(capital_status, "affordable", False)
    if not affordable:
        blockers.append("CAPITAL_INCOMPATIBLE")
        return 1, blockers, flags
    flags["capital_compatible"] = True
    score_ready = bool(
        analysis.action != SignalAction.SELL
        and analysis.bullish_score
        >= settings.mt5_automatic.minimum_signal_score
        and analysis.quality_score
        >= settings.mt5_automatic.minimum_quality_score
        and analysis.bullish_score - analysis.bearish_score
        >= settings.professional.minimum_directional_edge
    )
    if not score_ready:
        blockers.append(
            "BEARISH_OR_NO_EDGE"
            if analysis.action == SignalAction.SELL
            else "SCORE_OR_QUALITY"
        )
        return 2, blockers, flags
    flags["score_ready"] = True
    context = analysis.multi_timeframe
    context_ready = bool(
        context is not None
        and context.zone_bias != "SUPPLY"
        and context.higher_timeframe_bias != "BEARISH"
        and context.hourly_structure == "BULLISH"
    )
    if not context_ready:
        blockers.append("TOP_DOWN_CONTEXT")
        return 3, blockers, flags
    flags["top_down_context"] = True
    m15_ready = bool(
        context.fifteen_minute_confirmation
        or analysis.symbol in m15_staged
        or analysis.symbol in triggered
    )
    if not m15_ready:
        blockers.append("M15_CONFIRMATION")
        return 4, blockers, flags
    flags["m15_confirmed"] = True
    m5_ready = bool(
        context.five_minute_entry or analysis.symbol in triggered
    )
    if not m5_ready:
        blockers.append("M5_TRIGGER")
        return 5, blockers, flags
    flags["m5_triggered"] = True
    if submitted:
        flags["risk_approved"] = True
        flags["order_submitted"] = True
        return 8, blockers, flags
    if risk_failure:
        blockers.append("RISK_ENGINE")
        flags["risk_failure_reason"] = risk_failure
        return 6, blockers, flags
    action = str(cycle_result.get("action") or "")
    if action == "POSITION_OPEN":
        blockers.append("POSITION_ALREADY_OPEN")
    elif action == "DAILY_LIMIT":
        blockers.append("DAILY_LIMIT")
    elif action in {"LOCKED", "ASSISTANCE_REQUIRED"}:
        blockers.append("AUTOMATION_LOCKED")
    else:
        blockers.append("AWAITING_RISK_REVIEW")
    return 6, blockers, flags


def _market_availability(report, settings: AppSettings, *, now: datetime):
    analyses = {item.symbol for item in report.analyses}
    category_by_symbol = {
        symbol: category
        for category, symbols in settings.professional.watchlist.items()
        for symbol in symbols
    }
    rows = []
    for symbol, category in category_by_symbol.items():
        error = str(report.errors.get(symbol) or "")
        if symbol in analyses:
            status = "OPEN"
            reason = "Tick y velas recientes."
        elif _scheduled_closed(category, now, settings):
            status = "CLOSED"
            reason = "Fuera de la sesión semanal configurada."
        elif any(
            token in error.lower()
            for token in ("atrasad", "precio reciente", "mercado cerrado")
        ):
            status = "STALE"
            reason = error or "Datos atrasados."
        else:
            status = "ERROR"
            reason = error or "No se recibieron datos utilizables."
        rows.append(
            {
                "symbol": symbol,
                "category": category,
                "status": status,
                "reason": reason,
            }
        )
    return rows


def _scheduled_closed(
    category: str,
    now: datetime,
    settings: AppSettings,
) -> bool:
    configured = settings.mt5_opportunity_funnel
    if category == "cripto_cfd" and configured.crypto_always_open:
        return False
    minute = now.weekday() * 24 * 60 + now.hour * 60 + now.minute
    close = (
        configured.weekly_close_weekday_utc * 24 * 60
        + configured.weekly_close_hour_utc * 60
    )
    opening = (
        configured.weekly_open_weekday_utc * 24 * 60
        + configured.weekly_open_hour_utc * 60
    )
    return close <= minute < opening


def _value(item, name: str, default=None):
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
