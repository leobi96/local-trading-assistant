from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from local_trading_assistant.assisted.service import AssistedTradingService
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.execution.execution_engine import SandboxExecutionEngine
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class AssistedFakeExchange:
    def __init__(self):
        self.ask = 100.0
        self.create_calls = 0
        self.cancel_calls = 0
        self.quote_free = 100.0

    def fetch_ticker(self, symbol):
        return {"bid": self.ask - 0.1, "ask": self.ask, "last": self.ask}

    def fetch_market_constraints(self, symbol):
        return {
            "minimum_amount": 0.00001,
            "minimum_cost": 5,
            "amount_precision": 6,
            "price_precision": 2,
        }

    def fetch_balance(self):
        return {
            "free": {"USDT": self.quote_free, "BTC": 0},
            "used": {},
            "total": {"USDT": self.quote_free, "BTC": 0},
        }

    def create_limit_order(self, symbol, side, amount, price, client_order_id):
        self.create_calls += 1
        return {
            "id": f"remote-{self.create_calls}",
            "status": "open",
            "amount": amount,
            "filled": 0,
            "remaining": amount,
        }

    def fetch_open_orders(self, symbol=None):
        return []

    def fetch_order(self, exchange_order_id, symbol):
        return {
            "id": exchange_order_id,
            "status": "open",
            "amount": 0.1,
            "filled": 0,
            "remaining": 0.1,
        }

    def cancel_order(self, exchange_order_id, symbol):
        self.cancel_calls += 1
        return {
            "id": exchange_order_id,
            "status": "canceled",
            "amount": 0.1,
            "filled": 0,
            "remaining": 0.1,
        }


@pytest.fixture
def assisted_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


@pytest.fixture
def assisted_settings(settings):
    return settings.model_copy(
        update={
            "sandbox": settings.sandbox.model_copy(update={"enabled": True}),
            "assisted": settings.assisted.model_copy(update={"enabled": True}),
        }
    )


@pytest.fixture
def assisted_signal():
    return TradingSignal(
        symbol="BTC/USDT",
        timeframe="15m",
        action=SignalAction.BUY,
        score=85,
        observed_price=100,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 2},
        reasons_for=["Señal técnica favorable"],
        reasons_against=[],
        confidence=0.85,
        source="technical_indicators",
    )


def service(factory, exchange, settings):
    execution = SandboxExecutionEngine(factory, exchange, settings.sandbox)
    return AssistedTradingService(factory, exchange, execution, settings), execution


def test_assisted_mode_is_disabled_by_default(
    settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    execution = SandboxExecutionEngine(
        assisted_factory,
        exchange,
        settings.sandbox.model_copy(update={"enabled": True}),
    )
    assisted = AssistedTradingService(
        assisted_factory, exchange, execution, settings
    )
    with pytest.raises(ConfigurationError, match="desactivado"):
        assisted.prepare(assisted_signal)


def test_proposal_contains_complete_risk_plan(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    proposal = assisted.prepare(assisted_signal)
    assert proposal.status == "PREPARED"
    assert proposal.quantity > 0
    assert 0 < proposal.stop_loss < proposal.entry_price
    assert proposal.take_profit > proposal.entry_price
    assert proposal.risk_percentage <= 0.005
    assert proposal.confirmation_phrase.endswith(proposal.id)
    assert exchange.create_calls == 0


def test_wrong_confirmation_never_sends(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    proposal = assisted.prepare(assisted_signal)
    with pytest.raises(ConfigurationError, match="incorrecta"):
        assisted.confirm(proposal.id, "incorrecta")
    assert exchange.create_calls == 0


def test_correct_confirmation_sends_exactly_once(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    proposal = assisted.prepare(assisted_signal)
    submitted = assisted.confirm(
        proposal.id, proposal.confirmation_phrase
    )
    assert submitted.status == "SUBMITTED"
    assert submitted.order_status == "OPEN"
    assert exchange.create_calls == 1
    with pytest.raises(ConfigurationError, match="SUBMITTED"):
        assisted.confirm(proposal.id, proposal.confirmation_phrase)
    assert exchange.create_calls == 1


def test_expired_proposal_is_not_sent(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    start = datetime.now(timezone.utc)
    proposal = assisted.prepare(assisted_signal, now=start)
    result = assisted.confirm(
        proposal.id,
        proposal.confirmation_phrase,
        now=start + timedelta(minutes=6),
    )
    assert result.status == "EXPIRED"
    assert exchange.create_calls == 0


def test_price_change_marks_proposal_stale(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    proposal = assisted.prepare(assisted_signal)
    exchange.ask = 102
    result = assisted.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "STALE"
    assert exchange.create_calls == 0


def test_balance_change_requires_a_new_proposal(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    proposal = assisted.prepare(assisted_signal)
    exchange.quote_free = 10
    result = assisted.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "STALE"
    assert exchange.create_calls == 0


def test_emergency_blocks_pending_proposal_without_sending(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, execution = service(
        assisted_factory, exchange, assisted_settings
    )
    proposal = assisted.prepare(assisted_signal)
    execution.emergency_stop()
    result = assisted.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "BLOCKED"
    assert exchange.create_calls == 0


def test_prepared_proposal_recovers_after_service_restart(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, execution = service(
        assisted_factory, exchange, assisted_settings
    )
    proposal = assisted.prepare(assisted_signal)
    recovered = AssistedTradingService(
        assisted_factory, exchange, execution, assisted_settings
    )
    assert recovered.get(proposal.id).model_dump() == proposal.model_dump()


def test_hold_signal_is_blocked_before_confirmation(
    assisted_settings, assisted_factory, assisted_signal
):
    exchange = AssistedFakeExchange()
    assisted, _ = service(assisted_factory, exchange, assisted_settings)
    hold = assisted_signal.model_copy(update={"action": SignalAction.HOLD})
    proposal = assisted.prepare(hold)
    assert proposal.status == "BLOCKED"
    assert "no es de compra" in proposal.reason
    assert exchange.create_calls == 0
