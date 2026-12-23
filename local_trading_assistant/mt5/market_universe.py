from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.security import redact_secrets


@dataclass(frozen=True)
class _Candidate:
    category: str
    symbol: str
    spread_rate: float
    minimum_notional: float


class Mt5MarketUniverseService:
    """Elige mercados negociables sin relajar exposición ni riesgo."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    def select(
        self,
        client,
        *,
        account_equity: float,
        rotation_slot: int | None = None,
    ) -> dict:
        configured_capital = self.settings.mt5.demo_operating_capital
        operating_capital = min(
            float(account_equity),
            (
                float(configured_capital)
                if configured_capital is not None
                else float(account_equity)
            ),
        )
        maximum_notional = (
            operating_capital * self.settings.mt5.maximum_notional_fraction
        )
        universe = self.settings.mt5_market_universe
        if rotation_slot is None:
            rotation_slot = int(datetime.now(timezone.utc).timestamp() // 60)
        candidates: dict[str, list[_Candidate]] = {}
        rejected: dict[str, str] = {}
        total_candidates = 0

        for category, symbols in self.settings.professional.watchlist.items():
            candidates[category] = []
            for symbol in symbols:
                total_candidates += 1
                try:
                    ticker = client.fetch_ticker(symbol)
                    constraints = client.fetch_market_constraints(symbol)
                    path = str(constraints.get("path") or "")
                    trade_mode = int(constraints.get("trade_mode", -1))
                    if any(
                        fragment in path
                        for fragment in universe.forbidden_path_fragments
                    ):
                        rejected[symbol] = "Mercado futuro prohibido."
                        continue
                    if not any(
                        fragment in path
                        for fragment in universe.allowed_path_fragments
                    ):
                        rejected[symbol] = (
                            "La familia del instrumento no está autorizada."
                        )
                        continue
                    if trade_mode != 4:
                        rejected[symbol] = (
                            "El instrumento no permite negociación completa."
                        )
                        continue
                    bid = float(ticker["bid"])
                    ask = float(ticker["ask"])
                    midpoint = (bid + ask) / 2
                    spread_rate = (ask - bid) / midpoint
                    if spread_rate > self.settings.risk.maximum_spread_rate:
                        rejected[symbol] = (
                            "Spread superior al máximo configurado."
                        )
                        continue
                    minimum_volume = float(constraints["minimum_amount"])
                    minimum_notional = (
                        client.notional_for_one_lot(symbol, ask)
                        * minimum_volume
                    )
                    if minimum_notional > maximum_notional + 1e-8:
                        rejected[symbol] = (
                            "El lote mínimo supera la exposición permitida."
                        )
                        continue
                    candidates[category].append(
                        _Candidate(
                            category=category,
                            symbol=symbol,
                            spread_rate=spread_rate,
                            minimum_notional=minimum_notional,
                        )
                    )
                except Exception as exc:
                    rejected[symbol] = (
                        "No se pudo validar el mercado: "
                        f"{redact_secrets(exc)}"
                    )

        selected: dict[str, list[str]] = {}
        selected_rows: list[_Candidate] = []
        for category, rows in candidates.items():
            rows.sort(
                key=lambda row: (row.spread_rate, row.minimum_notional)
            )
            category_limit = int(universe.category_limits.get(category, 0))
            remaining = max(
                0, universe.maximum_scanned_symbols - len(selected_rows)
            )
            take = min(category_limit, remaining, len(rows))
            if take:
                start = (int(rotation_slot) * take) % len(rows)
                rotated = rows[start:] + rows[:start]
                chosen = rotated[:take]
            else:
                chosen = []
            if chosen:
                selected[category] = [row.symbol for row in chosen]
                selected_rows.extend(chosen)
            chosen_symbols = {row.symbol for row in chosen}
            for row in rows:
                if row.symbol in chosen_symbols:
                    continue
                rejected[row.symbol] = (
                    "Compatible, reservado para rotación en próximos ciclos."
                )

        compatible = sorted(
            row.symbol for rows in candidates.values() for row in rows
        )
        return {
            "enabled": True,
            "candidate_count": total_candidates,
            "compatible_count": len(compatible),
            "selected_count": len(selected_rows),
            "operating_capital": operating_capital,
            "maximum_notional": maximum_notional,
            "rotation_slot": int(rotation_slot),
            "watchlist": selected,
            "selected_symbols": [row.symbol for row in selected_rows],
            "compatible_symbols": compatible,
            "selection": [
                {
                    "symbol": row.symbol,
                    "category": row.category,
                    "spread_rate": row.spread_rate,
                    "minimum_notional": row.minimum_notional,
                }
                for row in selected_rows
            ],
            "rejected": rejected,
        }
