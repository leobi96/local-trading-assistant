from datetime import datetime, timedelta, timezone

import pytest

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.execution.paper_broker import (
    REACTIVATE_CONFIRMATION,
    RESET_CONFIRMATION,
    PaperBroker,
)
from local_trading_assistant.risk.models import MarketConstraints
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


@pytest.fixture
def paper_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


@pytest.fixture
def buy_signal():
    return TradingSignal(
        symbol="BTC/USDT",
        timeframe="15m",
        action=SignalAction.BUY,
        score=85,
        observed_price=100,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 2},
        reasons_for=["EMA y MACD favorables"],
        reasons_against=[],
        confidence=0.85,
        source="technical_indicators",
    )


@pytest.fixture
def market_constraints():
    return MarketConstraints(
        minimum_amount=0.00001,
        minimum_cost=5,
        amount_precision=6,
        price_precision=2,
    )


def test_commission_is_deducted_and_state_recovers(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    plan = broker.submit_signal(
        buy_signal,
        atr=2,
        constraints=market_constraints,
        ask=100,
        client_order_id="one",
    )
    assert plan.allowed
    snapshot = broker.account_snapshot(100)
    assert snapshot["available_cash"] < (
        settings.paper.initial_capital - plan.quantity * 100
    )
    assert snapshot["position"]["stop_loss"] > 0

    recovered = PaperBroker(paper_factory, settings.paper, settings.risk)
    recovered_snapshot = recovered.account_snapshot(100)
    assert recovered_snapshot["position"]["id"] == snapshot["position"]["id"]
    assert recovered_snapshot["available_cash"] == pytest.approx(
        snapshot["available_cash"]
    )


def test_duplicate_order_is_not_executed_twice(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    first = broker.submit_signal(
        buy_signal,
        atr=2,
        constraints=market_constraints,
        client_order_id="same-id",
    )
    second = broker.submit_signal(
        buy_signal,
        atr=2,
        constraints=market_constraints,
        client_order_id="same-id",
    )
    assert first.allowed
    assert not second.allowed
    assert "duplicada" in second.reason
    assert len([o for o in broker.order_history() if o["status"] == "EXECUTED"]) == 1


def test_trailing_stop_never_moves_down(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    broker.submit_signal(buy_signal, atr=2, constraints=market_constraints, ask=100)
    before = broker.account_snapshot(100)["position"]["stop_loss"]
    position = broker.account_snapshot(104)["position"]
    initial_risk = position["entry_price"] - position["initial_stop"]
    activation_price = position["entry_price"] + initial_risk
    broker.update_position(observed_price=activation_price + 1)
    after = broker.account_snapshot(activation_price + 1)["position"]["stop_loss"]
    assert after >= before
    broker.update_position(observed_price=activation_price + 0.5)
    final_position = broker.account_snapshot(activation_price + 0.5)["position"]
    if final_position:
        assert final_position["stop_loss"] >= after


def test_emergency_closes_position_and_blocks_new_orders(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    broker.submit_signal(buy_signal, atr=2, constraints=market_constraints)
    broker.set_emergency_stop(True)
    result = broker.update_position(observed_price=100, emergency=True)
    assert result["closed"]
    assert result["reason"] == "Parada de emergencia"
    blocked = broker.submit_signal(
        buy_signal, atr=2, constraints=market_constraints
    )
    assert not blocked.allowed
    assert "emergencia" in blocked.reason


def test_pending_order_can_be_cancelled(
    settings, paper_factory
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    order_id = broker.create_pending_order({"side": "BUY"})
    assert broker.cancel_order(order_id)
    assert broker.order_history()[0]["status"] == "CANCELLED"


def test_simulated_rejection_is_saved_without_opening_position(
    settings, paper_factory, buy_signal, market_constraints
):
    paper = settings.paper.model_copy(update={"rejection_probability": 1.0})
    broker = PaperBroker(
        paper_factory,
        paper,
        settings.risk,
        random_source=lambda: 0,
    )
    result = broker.submit_signal(
        buy_signal, atr=2, constraints=market_constraints
    )
    assert not result.allowed
    assert "RECHAZADA" in result.reason
    assert broker.account_snapshot()["position"] is None
    assert broker.order_history()[0]["status"] == "REJECTED"


def test_opposite_signal_closes_open_position(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    broker.submit_signal(buy_signal, atr=2, constraints=market_constraints)
    result = broker.update_position(
        observed_price=101, bid=101, opposite_signal=True
    )
    assert result["closed"]
    assert result["reason"] == "Señal contraria"


def test_account_reset_and_reactivation_require_exact_confirmation(
    settings, paper_factory
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    assert not broker.reset_account("incorrecta")
    assert broker.reset_account(RESET_CONFIRMATION, 25)
    assert broker.account_snapshot()["available_cash"] == 25
    assert not broker.reactivate_after_losses("incorrecta")
    assert broker.reactivate_after_losses(REACTIVATE_CONFIRMATION)


def test_three_realized_losses_lock_paper_account(
    settings, paper_factory, buy_signal, market_constraints
):
    broker = PaperBroker(paper_factory, settings.paper, settings.risk)
    start = datetime.now(timezone.utc) - timedelta(hours=3)
    for index in range(3):
        moment = start + timedelta(minutes=31 * index)
        plan = broker.submit_signal(
            buy_signal,
            atr=2,
            constraints=market_constraints,
            ask=100,
            now=moment,
        )
        assert plan.allowed
        closed = broker.update_position(
            observed_price=95,
            bid=95,
            now=moment + timedelta(minutes=1),
        )
        assert closed["net_pnl"] < 0
    snapshot = broker.account_snapshot()
    assert snapshot["consecutive_losses"] == 3
    assert snapshot["locked_after_losses"]
