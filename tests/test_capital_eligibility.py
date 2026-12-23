from datetime import datetime, timezone
from types import SimpleNamespace

from local_trading_assistant.analysis.models import (
    MarketRegime,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.mt5.capital_eligibility import (
    evaluate_capital_eligibility,
)


def _analysis(symbol: str, category: str) -> ProfessionalAnalysis:
    return ProfessionalAnalysis(
        symbol=symbol,
        category=category,
        timeframe="15m",
        timestamp=datetime.now(timezone.utc),
        price=100,
        action=SignalAction.HOLD,
        bullish_score=50,
        bearish_score=10,
        quality_score=90,
        confidence=0.5,
        regime=MarketRegime.RANGE,
        statistics={},
        indicators={},
        reasons=[],
        warnings=[],
    )


class CapitalBroker:
    snapshot = SimpleNamespace(
        account=SimpleNamespace(equity=2995.85)
    )

    def ticker(self, symbol):
        return {"ask": 100}

    def constraints(self, symbol):
        return {
            "minimum_amount": 0.1 if symbol == "ETHUSD" else 0.01
        }

    def notional_for_one_lot(self, symbol, entry):
        return 1892.5 if symbol == "ETHUSD" else 288_250


def test_capital_universe_separates_execution_from_observation(settings):
    report = ProfessionalScanReport(
        analyses=[
            _analysis("XAGUSD", "metales"),
            _analysis("ETHUSD", "cripto_cfd"),
        ]
    )
    statuses = evaluate_capital_eligibility(
        report, CapitalBroker(), settings
    )
    assert statuses["ETHUSD"].affordable
    assert statuses["ETHUSD"].minimum_notional == 189.25
    assert not statuses["XAGUSD"].affordable
    assert statuses["XAGUSD"].required_capital == 11_530
    assert statuses["XAGUSD"].maximum_notional < 750
