from datetime import datetime, timezone

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.mt5.diagnostic import (
    build_manual_demo_diagnostic_signal,
)


def test_diagnostic_signal_is_manual_labelled_and_does_not_hide_origin():
    observed = TradingSignal(
        symbol="ETHUSD",
        timeframe="15m",
        action=SignalAction.HOLD,
        score=25,
        observed_price=1900,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 20},
        reasons_for=["Mercado lateral"],
        reasons_against=["Sin señal"],
        confidence=0.25,
        source="professional_multi_factor",
        metadata={"regime": "RANGE"},
    )
    diagnostic = build_manual_demo_diagnostic_signal(
        observed, minimum_score=75
    )
    assert diagnostic.action == SignalAction.BUY
    assert diagnostic.score == 75
    assert diagnostic.confidence == 0
    assert diagnostic.source == "manual_diagnostic"
    assert diagnostic.metadata["diagnostic"] is True
    assert diagnostic.metadata["original_action"] == "HOLD"
    assert diagnostic.metadata["original_score"] == 25
    assert "No es una recomendación" in diagnostic.reasons_against[0]
