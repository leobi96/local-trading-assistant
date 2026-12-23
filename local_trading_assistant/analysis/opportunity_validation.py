from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.storage.repositories import (
    Mt5OpportunityValidationSnapshotRepository,
    Mt5ShadowOpportunityRepository,
)


class Mt5OpportunityValidationService:
    """Chronological validation of observed shadow outcomes only."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.source = Mt5ShadowOpportunityRepository(session_factory)
        self.snapshots = Mt5OpportunityValidationSnapshotRepository(
            session_factory
        )

    def refresh(self, *, now: datetime | None = None) -> dict:
        configured = self.settings.mt5_opportunity_validation
        if not configured.enabled:
            return {"enabled": False}
        now = _as_utc(now or datetime.now(timezone.utc))
        latest = self.snapshots.latest()
        if latest is not None:
            age = now - _as_utc(latest["generated_at"])
            if age < timedelta(minutes=configured.refresh_minutes):
                return self._metadata(latest["payload"], cached=True)
        payload = self.build(now=now)
        self.snapshots.save(payload)
        return self._metadata(payload, cached=False)

    def build(self, *, now: datetime | None = None) -> dict:
        configured = self.settings.mt5_opportunity_validation
        now = _as_utc(now or datetime.now(timezone.utc))
        since = now - timedelta(days=configured.lookback_days)
        records = [
            item
            for item in self.source.resolved(since=since)
            if _as_utc(item["signal_timestamp"]) <= now
        ]
        records.sort(key=lambda item: _as_utc(item["signal_timestamp"]))
        split = _chronological_split(records, configured)
        grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
        session_settings = self.settings.mt5_opportunity_evidence
        for item in records:
            session_name = _session_name(
                _as_utc(item["signal_timestamp"]).hour,
                session_settings,
            )
            grouped[(str(item["symbol"]), session_name)].append(item)
        ordered_groups = sorted(
            grouped.items(),
            key=lambda item: (-len(item[1]), item[0]),
        )[: configured.maximum_combinations]
        combinations = [
            _validate_combination(
                symbol=symbol,
                session_name=session_name,
                records=values,
                split=split,
                configured=configured,
            )
            for (symbol, session_name), values in ordered_groups
        ]
        counts = Counter(item["status"] for item in combinations)
        overall_status = _overall_status(counts)
        data_cutoff = (
            max(_as_utc(item["signal_timestamp"]) for item in records)
            if records
            else None
        )
        return {
            "enabled": True,
            "phase": 29,
            "observational_only": True,
            "execution_filters_changed": False,
            "automatic_apply_filters": False,
            "short_entries_enabled": False,
            "leverage_enabled": False,
            "future_information_used": False,
            "chronological_split": True,
            "generated_at": now,
            "data_cutoff_at": data_cutoff,
            "lookback_days": configured.lookback_days,
            "source_samples": len(records),
            "overall_status": overall_status,
            "classification_counts": dict(counts),
            "split": _split_payload(split),
            "cost_stress_multipliers": list(
                configured.cost_stress_multipliers
            ),
            "minimum_combination_samples": (
                configured.minimum_combination_samples
            ),
            "minimum_segment_samples": configured.minimum_segment_samples,
            "minimum_profit_factor": configured.minimum_profit_factor,
            "walk_forward_folds": configured.walk_forward_folds,
            "minimum_walk_forward_pass_rate": (
                configured.minimum_walk_forward_pass_rate
            ),
            "combinations": combinations,
        }

    @staticmethod
    def _metadata(payload: dict, *, cached: bool) -> dict:
        generated_at = payload.get("generated_at")
        return {
            "enabled": True,
            "snapshot_available": True,
            "cached": cached,
            "generated_at": (
                generated_at.isoformat()
                if isinstance(generated_at, datetime)
                else generated_at
            ),
            "source_samples": int(payload.get("source_samples", 0)),
            "overall_status": payload.get(
                "overall_status", "INSUFFICIENT"
            ),
            "execution_filters_changed": False,
            "automatic_apply_filters": False,
        }


def _chronological_split(records: list[dict], configured) -> dict:
    timestamps = sorted(
        {_as_utc(item["signal_timestamp"]) for item in records}
    )
    if len(timestamps) < 3:
        return {
            "development": list(records),
            "validation": [],
            "out_of_sample": [],
            "development_cutoff": timestamps[-1] if timestamps else None,
            "validation_cutoff": None,
        }
    development_end = max(
        1, int(len(timestamps) * configured.development_fraction)
    )
    validation_end = development_end + max(
        1, int(len(timestamps) * configured.validation_fraction)
    )
    validation_end = min(validation_end, len(timestamps) - 1)
    development_cutoff = timestamps[development_end - 1]
    validation_cutoff = timestamps[validation_end - 1]
    split = {
        "development": [],
        "validation": [],
        "out_of_sample": [],
        "development_cutoff": development_cutoff,
        "validation_cutoff": validation_cutoff,
    }
    for item in records:
        timestamp = _as_utc(item["signal_timestamp"])
        if timestamp <= development_cutoff:
            split["development"].append(item)
        elif timestamp <= validation_cutoff:
            split["validation"].append(item)
        else:
            split["out_of_sample"].append(item)
    return split


def _validate_combination(
    *,
    symbol: str,
    session_name: str,
    records: list[dict],
    split: dict,
    configured,
) -> dict:
    record_keys = {item["shadow_key"] for item in records}
    segments = {
        name: [
            item
            for item in split[name]
            if item["shadow_key"] in record_keys
        ]
        for name in ("development", "validation", "out_of_sample")
    }
    normal_multiplier, adverse_multiplier, extreme_multiplier = (
        configured.cost_stress_multipliers
    )
    base = {
        name: _scenario_metrics(values, normal_multiplier)
        for name, values in segments.items()
    }
    out_of_sample_stress = {
        "normal": base["out_of_sample"],
        "adverse": _scenario_metrics(
            segments["out_of_sample"], adverse_multiplier
        ),
        "extreme": _scenario_metrics(
            segments["out_of_sample"], extreme_multiplier
        ),
    }
    walk_forward = _walk_forward(
        records,
        configured=configured,
        normal_multiplier=normal_multiplier,
        adverse_multiplier=adverse_multiplier,
    )
    status, reasons = _classify(
        total_samples=len(records),
        segments=base,
        out_of_sample_stress=out_of_sample_stress,
        walk_forward=walk_forward,
        configured=configured,
    )
    return {
        "combination": f"{symbol}|{session_name}",
        "symbol": symbol,
        "session": session_name,
        "samples": len(records),
        "status": status,
        "reasons": reasons,
        "development": base["development"],
        "validation": base["validation"],
        "out_of_sample": base["out_of_sample"],
        "out_of_sample_stress": out_of_sample_stress,
        "walk_forward": walk_forward,
    }


def _scenario_metrics(records: list[dict], multiplier: float) -> dict:
    returns = [_stressed_return(item, multiplier) for item in records]
    gains = sum(value for value in returns if value > 0)
    losses = abs(sum(value for value in returns if value < 0))
    return {
        "samples": len(returns),
        "cost_multiplier": multiplier,
        "favorable_rate": (
            sum(value > 0 for value in returns) / len(returns)
            if returns
            else None
        ),
        "average_net_return": (
            sum(returns) / len(returns) if returns else None
        ),
        "cumulative_net_return": sum(returns) if returns else None,
        "profit_factor": gains / losses if losses else None,
    }


def _stressed_return(item: dict, multiplier: float) -> float:
    estimated_cost = float(item.get("estimated_cost_rate") or 0)
    gross = item.get("gross_return")
    if gross is None:
        gross = float(item.get("net_return") or 0) + estimated_cost
    return float(gross) - estimated_cost * multiplier


def _walk_forward(
    records: list[dict],
    *,
    configured,
    normal_multiplier: float,
    adverse_multiplier: float,
) -> dict:
    ordered = sorted(
        records, key=lambda item: _as_utc(item["signal_timestamp"])
    )
    folds_requested = configured.walk_forward_folds
    fold_size = max(
        configured.minimum_segment_samples,
        len(ordered) // (folds_requested + 2),
    )
    initial_training = len(ordered) - fold_size * folds_requested
    if initial_training < configured.minimum_segment_samples:
        return {
            "folds": 0,
            "passed_folds": 0,
            "pass_rate": None,
            "minimum_pass_rate": configured.minimum_walk_forward_pass_rate,
            "details": [],
        }
    details = []
    for index in range(folds_requested):
        validation_start = initial_training + index * fold_size
        validation_end = min(validation_start + fold_size, len(ordered))
        training = ordered[:validation_start]
        future = ordered[validation_start:validation_end]
        if len(future) < configured.minimum_segment_samples:
            continue
        train_metrics = _scenario_metrics(training, normal_multiplier)
        future_metrics = _scenario_metrics(future, adverse_multiplier)
        passed = _passes(
            train_metrics, configured.minimum_segment_samples, configured
        ) and _passes(
            future_metrics, configured.minimum_segment_samples, configured
        )
        details.append(
            {
                "fold": index + 1,
                "training_samples": len(training),
                "future_samples": len(future),
                "future_start": _as_utc(
                    future[0]["signal_timestamp"]
                ).isoformat(),
                "future_end": _as_utc(
                    future[-1]["signal_timestamp"]
                ).isoformat(),
                "future_average_net_return": future_metrics[
                    "average_net_return"
                ],
                "future_profit_factor": future_metrics["profit_factor"],
                "passed": passed,
            }
        )
    passed_folds = sum(item["passed"] for item in details)
    return {
        "folds": len(details),
        "passed_folds": passed_folds,
        "pass_rate": passed_folds / len(details) if details else None,
        "minimum_pass_rate": configured.minimum_walk_forward_pass_rate,
        "details": details,
    }


def _classify(
    *,
    total_samples: int,
    segments: dict,
    out_of_sample_stress: dict,
    walk_forward: dict,
    configured,
) -> tuple[str, list[str]]:
    minimum = configured.minimum_segment_samples
    if total_samples < configured.minimum_combination_samples:
        return "INSUFFICIENT", [
            "No alcanza el mínimo total por combinación."
        ]
    missing = [
        name
        for name, metrics in segments.items()
        if metrics["samples"] < minimum
    ]
    if missing:
        return "INSUFFICIENT", [
            "Muestra insuficiente en: " + ", ".join(missing) + "."
        ]
    if not _passes(segments["development"], minimum, configured):
        return "REJECTED", [
            "La ventaja no fue positiva durante desarrollo."
        ]
    if not _passes(segments["validation"], minimum, configured):
        return "REJECTED", [
            "La hipótesis de desarrollo no se sostuvo en validación."
        ]
    if not _passes(segments["out_of_sample"], minimum, configured):
        return "REJECTED", [
            "La hipótesis falló en el periodo fuera de muestra."
        ]
    if not _passes(out_of_sample_stress["adverse"], minimum, configured):
        return "PROMISING", [
            "Fue positiva fuera de muestra, pero no resistió costes adversos."
        ]
    pass_rate = walk_forward.get("pass_rate")
    if (
        pass_rate is None
        or pass_rate < configured.minimum_walk_forward_pass_rate
    ):
        return "PROMISING", [
            "Falta consistencia suficiente en walk-forward."
        ]
    return "VALIDATED_OUT_OF_SAMPLE", [
        "Positiva en desarrollo, validación, fuera de muestra, costes "
        "adversos y walk-forward."
    ]


def _passes(metrics: dict, minimum_samples: int, configured) -> bool:
    if metrics["samples"] < minimum_samples:
        return False
    average = metrics.get("average_net_return")
    profit_factor = metrics.get("profit_factor")
    return bool(
        average is not None
        and average > 0
        and (
            profit_factor is None
            or profit_factor >= configured.minimum_profit_factor
        )
    )


def _split_payload(split: dict) -> dict:
    payload = {}
    for name in ("development", "validation", "out_of_sample"):
        values = split[name]
        payload[name] = {
            "samples": len(values),
            "start": (
                _as_utc(values[0]["signal_timestamp"]).isoformat()
                if values
                else None
            ),
            "end": (
                _as_utc(values[-1]["signal_timestamp"]).isoformat()
                if values
                else None
            ),
        }
    return payload


def _overall_status(counts: Counter) -> str:
    if counts.get("VALIDATED_OUT_OF_SAMPLE"):
        return "HAS_VALIDATED_CANDIDATES"
    if counts.get("PROMISING"):
        return "PROMISING_ONLY"
    if counts.get("REJECTED"):
        return "NO_VALIDATED_EDGE"
    return "INSUFFICIENT"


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


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
