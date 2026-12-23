from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import NormalDist, median

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


class Mt5OpportunityEvidenceService:
    """Segments resolved shadow outcomes without changing execution rules."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5ShadowOpportunityRepository(session_factory)

    def build(self, *, now: datetime | None = None) -> dict:
        configured = self.settings.mt5_opportunity_evidence
        if not configured.enabled:
            return {"enabled": False}
        now = _as_utc(now or datetime.now(timezone.utc))
        since = now - timedelta(days=configured.lookback_days)
        records = self.repository.resolved(since=since)
        overall = _metrics(
            records,
            minimum_samples=configured.minimum_total_samples,
            confidence_level=configured.confidence_level,
        )
        return {
            "enabled": True,
            "observational_only": True,
            "execution_filters_changed": False,
            "automatic_calibration_enabled": False,
            "future_information_used": False,
            "costs_included": True,
            "lookback_days": configured.lookback_days,
            "data_since_utc": since.isoformat(),
            "data_cutoff_utc": now.isoformat(),
            "minimum_total_samples": configured.minimum_total_samples,
            "minimum_group_samples": configured.minimum_group_samples,
            "calibration_review_ready": overall["minimum_sample_reached"],
            "overall": overall,
            "by_symbol": _grouped_metrics(
                records,
                key=lambda item: str(item["symbol"]),
                minimum_samples=configured.minimum_group_samples,
                confidence_level=configured.confidence_level,
                maximum_rows=configured.maximum_rows_per_group,
            ),
            "by_session": _grouped_metrics(
                records,
                key=lambda item: _session_name(
                    _as_utc(item["signal_timestamp"]).hour,
                    configured,
                ),
                minimum_samples=configured.minimum_group_samples,
                confidence_level=configured.confidence_level,
                maximum_rows=configured.maximum_rows_per_group,
            ),
            "by_primary_blocker": _grouped_metrics(
                records,
                key=lambda item: _primary_blocker(item.get("blockers") or []),
                minimum_samples=configured.minimum_group_samples,
                confidence_level=configured.confidence_level,
                maximum_rows=configured.maximum_rows_per_group,
            ),
        }


def _grouped_metrics(
    records: list[dict],
    *,
    key,
    minimum_samples: int,
    confidence_level: float,
    maximum_rows: int,
) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in records:
        grouped[key(item)].append(item)
    rows = [
        {
            "group": name,
            **_metrics(
                values,
                minimum_samples=minimum_samples,
                confidence_level=confidence_level,
            ),
        }
        for name, values in grouped.items()
    ]
    rows.sort(
        key=lambda item: (
            item["minimum_sample_reached"],
            item["samples"],
            item["average_net_return"] or 0.0,
        ),
        reverse=True,
    )
    return rows[:maximum_rows]


def _metrics(
    records: list[dict],
    *,
    minimum_samples: int,
    confidence_level: float,
) -> dict:
    usable = [
        item for item in records if item.get("net_return") is not None
    ]
    returns = [float(item["net_return"]) for item in usable]
    samples = len(returns)
    wins = sum(value > 0 for value in returns)
    losses = sum(value < 0 for value in returns)
    favorable_rate = wins / samples if samples else None
    interval = _wilson_interval(
        wins,
        samples,
        confidence_level=confidence_level,
    )
    gains = sum(value for value in returns if value > 0)
    gross_losses = abs(sum(value for value in returns if value < 0))
    profit_factor = gains / gross_losses if gross_losses else None
    average = sum(returns) / samples if samples else None
    minimum_reached = samples >= minimum_samples
    return {
        "samples": samples,
        "wins": wins,
        "losses": losses,
        "favorable_rate": favorable_rate,
        "favorable_rate_low": interval[0],
        "favorable_rate_high": interval[1],
        "average_net_return": average,
        "median_net_return": median(returns) if returns else None,
        "cumulative_net_return": sum(returns) if returns else None,
        "profit_factor": profit_factor,
        "average_favorable_excursion": _average_optional(
            usable, "maximum_favorable_excursion"
        ),
        "average_adverse_excursion": _average_optional(
            usable, "maximum_adverse_excursion"
        ),
        "minimum_sample_reached": minimum_reached,
        "minimum_samples": minimum_samples,
        "evidence_status": _evidence_status(
            minimum_reached=minimum_reached,
            favorable_rate=favorable_rate,
            average_net_return=average,
            profit_factor=profit_factor,
        ),
    }


def _wilson_interval(
    wins: int,
    samples: int,
    *,
    confidence_level: float,
) -> tuple[float | None, float | None]:
    if samples <= 0:
        return None, None
    z = NormalDist().inv_cdf(0.5 + confidence_level / 2)
    rate = wins / samples
    denominator = 1 + z * z / samples
    centre = rate + z * z / (2 * samples)
    spread = z * (
        (rate * (1 - rate) / samples + z * z / (4 * samples * samples))
        ** 0.5
    )
    return (
        max(0.0, (centre - spread) / denominator),
        min(1.0, (centre + spread) / denominator),
    )


def _evidence_status(
    *,
    minimum_reached: bool,
    favorable_rate: float | None,
    average_net_return: float | None,
    profit_factor: float | None,
) -> str:
    if not minimum_reached:
        return "INSUFFICIENT"
    if (
        favorable_rate is not None
        and favorable_rate > 0.5
        and average_net_return is not None
        and average_net_return > 0
        and (profit_factor is None or profit_factor > 1)
    ):
        return "POSITIVE_TENDENCY"
    if (
        favorable_rate is not None
        and favorable_rate < 0.5
        and average_net_return is not None
        and average_net_return < 0
        and profit_factor is not None
        and profit_factor < 1
    ):
        return "NEGATIVE_TENDENCY"
    return "MIXED"


def _session_name(hour: int, configured) -> str:
    if hour < configured.asia_end_hour_utc:
        return "ASIA"
    if hour < configured.london_end_hour_utc:
        return "LONDON"
    if hour < configured.overlap_end_hour_utc:
        return "LONDON_NEW_YORK_OVERLAP"
    if hour < configured.new_york_end_hour_utc:
        return "NEW_YORK"
    return "OFF_HOURS"


def _primary_blocker(blockers: list[str]) -> str:
    normalized = [str(item).lower() for item in blockers]
    priorities = (
        ("CAPITAL", ("capital permitido", "lote mínimo")),
        ("D1_H4_CONTEXT", ("d1/h4",)),
        ("H1_STRUCTURE", ("estructura h1",)),
        ("M15_CONFIRMATION", ("m15",)),
        ("M5_TRIGGER", ("m5",)),
        ("SIGNAL_HOLD", ("señal técnica", "hold")),
    )
    for code, tokens in priorities:
        if any(token in value for token in tokens for value in normalized):
            return code
    return "OTHER"


def _average_optional(records: list[dict], field: str) -> float | None:
    values = [
        float(item[field]) for item in records if item.get(field) is not None
    ]
    return sum(values) / len(values) if values else None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
