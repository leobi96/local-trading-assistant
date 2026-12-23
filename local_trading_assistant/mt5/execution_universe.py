from __future__ import annotations

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


class Mt5ExecutionUniverseService:
    """Ranks affordable symbols; it never overrides an execution gate."""

    def __init__(self, session_factory, settings: AppSettings) -> None:
        self.settings = settings
        self.repository = Mt5ShadowOpportunityRepository(session_factory)

    def build(self, report, capital_eligibility: dict) -> dict:
        configured = self.settings.mt5_execution_universe
        evidence = (
            self.repository.performance_by_symbol()
            if configured.use_evidence_for_ranking
            else {}
        )
        rows: list[dict] = []
        seen: set[str] = set()
        for analysis in report.analyses:
            if analysis.symbol in seen:
                continue
            seen.add(analysis.symbol)
            capital = capital_eligibility.get(analysis.symbol)
            affordable = bool(
                _value(capital, "affordable", default=False)
            )
            performance = evidence.get(analysis.symbol, {})
            samples = int(performance.get("samples") or 0)
            average = performance.get("average_net_return")
            profit_factor = performance.get("profit_factor")
            status, priority = _classify(
                affordable=affordable,
                samples=samples,
                average_net_return=average,
                profit_factor=profit_factor,
                minimum_samples=configured.minimum_resolved_samples,
                minimum_average=(
                    configured.minimum_average_net_return
                ),
                minimum_profit_factor=configured.minimum_profit_factor,
            )
            rows.append(
                {
                    "symbol": analysis.symbol,
                    "category": analysis.category,
                    "affordable": affordable,
                    "status": status,
                    "priority": priority,
                    "samples": samples,
                    "favorable_rate": performance.get("favorable_rate"),
                    "average_net_return": average,
                    "profit_factor": profit_factor,
                    "minimum_notional": _value(
                        capital, "minimum_notional"
                    ),
                    "maximum_notional": _value(
                        capital, "maximum_notional"
                    ),
                }
            )
        rows.sort(
            key=lambda row: (
                row["priority"],
                row["samples"],
                row["average_net_return"] or 0.0,
            ),
            reverse=True,
        )
        return {
            "enabled": configured.enabled,
            "ranking_only": True,
            "negative_evidence_blocks_orders": False,
            "minimum_resolved_samples": (
                configured.minimum_resolved_samples
            ),
            "compatible_symbols": [
                row["symbol"] for row in rows if row["affordable"]
            ],
            "validated_positive_symbols": [
                row["symbol"]
                for row in rows
                if row["status"] == "VERIFIED_POSITIVE"
            ],
            "priority_by_symbol": {
                row["symbol"]: row["priority"] for row in rows
            },
            "rows": rows,
        }


def _classify(
    *,
    affordable: bool,
    samples: int,
    average_net_return,
    profit_factor,
    minimum_samples: int,
    minimum_average: float,
    minimum_profit_factor: float,
) -> tuple[str, int]:
    if not affordable:
        return "NOT_COMPATIBLE", 0
    positive_average = (
        average_net_return is not None
        and average_net_return > minimum_average
    )
    positive_factor = (
        profit_factor is None
        or profit_factor >= minimum_profit_factor
    )
    if samples >= minimum_samples:
        if positive_average and positive_factor:
            return "VERIFIED_POSITIVE", 4
        return "CAUTION", 1
    if samples > 0 and positive_average:
        return "PROMISING", 3
    return "UNPROVEN", 2


def _value(item, name: str, default=None):
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)
