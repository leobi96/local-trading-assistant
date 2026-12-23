from datetime import datetime, timedelta, timezone

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.risk.models import (
    MarketConstraints,
    RiskState,
    TradeRequest,
)
from local_trading_assistant.risk.risk_engine import RiskEngine


def signal(action=SignalAction.BUY):
    return TradingSignal(
        symbol="BTC/USDT",
        timeframe="15m",
        action=action,
        score=80,
        observed_price=100,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 2},
        reasons_for=["Señal técnica"],
        reasons_against=[],
        confidence=0.8,
        source="test",
    )


def request(**updates):
    values = {"signal": signal(), "entry_price": 100, "atr": 2}
    values.update(updates)
    return TradeRequest(**values)


def state(**updates):
    values = {
        "capital": 1000,
        "available_cash": 1000,
        "realized_pnl_today": 0,
        "open_positions": 0,
        "consecutive_losses": 0,
    }
    values.update(updates)
    return RiskState(**values)


def market():
    return MarketConstraints(
        minimum_amount=0.00001,
        minimum_cost=5,
        amount_precision=6,
        price_precision=2,
    )


def test_signal_cannot_bypass_risk_engine(settings):
    engine = RiskEngine(settings.risk, settings.paper)
    decision = engine.evaluate(
        request(signal=signal(SignalAction.HOLD)), state(), market()
    )
    assert not decision.allowed
    assert "no es de compra" in decision.reason


def test_daily_loss_limit_stops_new_trades(settings):
    decision = RiskEngine(settings.risk, settings.paper).evaluate(
        request(),
        state(realized_pnl_today=-20),
        market(),
    )
    assert not decision.allowed
    assert "pérdida diaria máxima" in decision.reason


def test_three_consecutive_losses_require_manual_reactivation(settings):
    decision = RiskEngine(settings.risk, settings.paper).evaluate(
        request(),
        state(consecutive_losses=3, locked_after_losses=True),
        market(),
    )
    assert not decision.allowed
    assert "reactivación manual" in decision.reason


def test_cooldown_after_loss_is_enforced(settings):
    now = datetime.now(timezone.utc)
    decision = RiskEngine(settings.risk, settings.paper).evaluate(
        request(),
        state(last_loss_at=now - timedelta(minutes=10)),
        market(),
        now=now,
    )
    assert not decision.allowed
    assert "periodo de espera" in decision.reason


def test_emergency_stop_blocks_new_trade(settings):
    decision = RiskEngine(settings.risk, settings.paper).evaluate(
        request(), state(emergency_stop=True), market()
    )
    assert not decision.allowed
    assert "emergencia" in decision.reason


def test_every_allowed_trade_has_stop_and_minimum_reward_risk(settings):
    decision = RiskEngine(settings.risk, settings.paper).evaluate(
        request(), state(), market()
    )
    assert decision.allowed
    assert 0 < decision.stop_loss < decision.entry_price
    risk = decision.entry_price - decision.stop_loss
    reward = decision.take_profit - decision.entry_price
    assert reward / risk >= 1.5
    assert decision.risk_percentage <= 0.005
