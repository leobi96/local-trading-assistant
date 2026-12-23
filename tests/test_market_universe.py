from __future__ import annotations

from local_trading_assistant.mt5.market_universe import (
    Mt5MarketUniverseService,
)


class FakeUniverseClient:
    def __init__(self) -> None:
        self.ticks = {
            "AUDUSD": {"bid": 0.6997, "ask": 0.7000},
            "NZDUSD": {"bid": 0.5860, "ask": 0.5870},
            "EURUSD": {"bid": 1.1600, "ask": 1.1602},
            "US2000": {"bid": 2984.0, "ask": 2985.0},
            "NAS100.fs": {"bid": 20000.0, "ask": 20002.0},
            "ETHUSD": {"bid": 1866.0, "ask": 1867.0},
            "DOGUSD": {"bid": 0.0690, "ask": 0.0710},
        }
        self.minimum_volume = {
            "AUDUSD": 0.01,
            "NZDUSD": 0.01,
            "EURUSD": 0.01,
            "US2000": 0.1,
            "NAS100.fs": 0.1,
            "ETHUSD": 0.1,
            "DOGUSD": 0.1,
        }
        self.notional = {
            "AUDUSD": 70000,
            "NZDUSD": 58700,
            "EURUSD": 116000,
            "US2000": 2985,
            "NAS100.fs": 20002,
            "ETHUSD": 1867,
            "DOGUSD": 71,
        }

    def fetch_ticker(self, symbol: str) -> dict:
        return self.ticks[symbol]

    def fetch_market_constraints(self, symbol: str) -> dict:
        if symbol == "NAS100.fs":
            path = "Indices\\ROW_FUTURES\\NAS100.fs"
        elif symbol == "US2000":
            path = "Indices\\ROW_CASH\\US2000"
        elif symbol in {"ETHUSD", "DOGUSD"}:
            path = f"Crypto\\ROW_CRYPTO\\{symbol}"
        else:
            path = f"Forex\\ROW_STANDARD_FX\\{symbol}"
        return {
            "minimum_amount": self.minimum_volume[symbol],
            "path": path,
            "trade_mode": 4,
        }

    def notional_for_one_lot(self, symbol: str, _price: float) -> float:
        return self.notional[symbol]


def test_market_universe_rotates_only_safe_affordable_markets(settings):
    professional = settings.professional.model_copy(
        update={
            "watchlist": {
                "forex": ["AUDUSD", "NZDUSD", "EURUSD"],
                "mercados_cash": ["US2000", "NAS100.fs"],
                "cripto_cfd": ["ETHUSD", "DOGUSD"],
            }
        }
    )
    dynamic = settings.mt5_market_universe.model_copy(
        update={
            "maximum_scanned_symbols": 3,
            "category_limits": {
                "forex": 1,
                "mercados_cash": 1,
                "cripto_cfd": 1,
            },
        }
    )
    configured = settings.model_copy(
        update={
            "professional": professional,
            "mt5_market_universe": dynamic,
        }
    )

    result = Mt5MarketUniverseService(configured).select(
        FakeUniverseClient(), account_equity=3000, rotation_slot=0
    )

    assert result["candidate_count"] == 7
    assert result["selected_count"] == 3
    assert result["selected_symbols"] == ["AUDUSD", "US2000", "ETHUSD"]
    assert "NZDUSD" in result["compatible_symbols"]
    assert "rotación" in result["rejected"]["NZDUSD"]
    assert "exposición" in result["rejected"]["EURUSD"]
    assert "futuro" in result["rejected"]["NAS100.fs"]
    assert "Spread" in result["rejected"]["DOGUSD"]

    rotated = Mt5MarketUniverseService(configured).select(
        FakeUniverseClient(), account_equity=3000, rotation_slot=1
    )
    assert rotated["watchlist"]["forex"] == ["NZDUSD"]


def test_market_universe_never_raises_capital_to_reach_a_minimum(settings):
    professional = settings.professional.model_copy(
        update={"watchlist": {"forex": ["EURUSD"]}}
    )
    dynamic = settings.mt5_market_universe.model_copy(
        update={"category_limits": {"forex": 1}}
    )
    configured = settings.model_copy(
        update={
            "professional": professional,
            "mt5_market_universe": dynamic,
        }
    )

    result = Mt5MarketUniverseService(configured).select(
        FakeUniverseClient(), account_equity=3000, rotation_slot=0
    )

    assert result["maximum_notional"] == 750
    assert result["selected_symbols"] == []
    assert result["rejected"]["EURUSD"].startswith("El lote mínimo")
