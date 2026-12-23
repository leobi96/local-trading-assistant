from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from local_trading_assistant.core.enums import OrderStatus, SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.mt5.assisted_service import Mt5DemoAssistedService
from local_trading_assistant.mt5.execution_models import Mt5ExecutionResult
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class FakeBroker:
    def __init__(self):
        self.snapshot = SimpleNamespace(
            account=SimpleNamespace(
                equity=10_000.0, free_margin=10_000.0
            )
        )
        self.positions = []
        self.ask = 100.0

    def open_positions(self, symbol=None):
        return self.positions

    def ticker(self, symbol):
        return {
            "bid": self.ask - 0.1,
            "ask": self.ask,
            "last": self.ask - 0.05,
        }

    def constraints(self, symbol):
        return {
            "minimum_amount": 0.01,
            "amount_step": 0.01,
            "maximum_amount": 10,
            "contract_size": 1,
            "price_precision": 2,
            "point": 0.01,
            "minimum_stop_points": 10,
        }

    def loss_for_one_lot(self, symbol, entry, stop):
        return -(entry - stop)

    def margin_for_one_lot(self, symbol, entry):
        return 10

    def notional_for_one_lot(self, symbol, entry):
        return entry


class FakeExecution:
    def __init__(self):
        self.calls = 0
        self.request = None

    def submit(self, request):
        self.calls += 1
        self.request = request
        assert request.stop_loss > 0
        return Mt5ExecutionResult(
            client_order_id=request.client_order_id,
            status=OrderStatus.FILLED.value,
            ticket="123",
            filled_volume=request.volume,
            price=request.price,
        )


@pytest.fixture
def mt5_assisted_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


@pytest.fixture
def mt5_assisted_settings(settings):
    return settings.model_copy(
        update={
            "mt5": settings.mt5.model_copy(
                update={"enabled": True, "demo_execution_enabled": True}
            )
        }
    )


def buy_signal():
    return TradingSignal(
        symbol="BTCUSD",
        timeframe="15m",
        action=SignalAction.BUY,
        score=80,
        observed_price=100,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 2},
        reasons_for=["test"],
        reasons_against=[],
        confidence=0.8,
        source="mt5_demo",
    )


def test_mt5_assisted_requires_exact_manual_confirmation(
    mt5_assisted_settings, mt5_assisted_factory
):
    execution = FakeExecution()
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        FakeBroker(),
        execution,
        mt5_assisted_settings,
    )
    proposal = service.prepare(buy_signal())
    assert proposal.status == "PREPARED"
    assert proposal.stop_loss > 0
    with pytest.raises(ConfigurationError, match="incorrecta"):
        service.confirm(proposal.id, "comprar")
    assert execution.calls == 0
    result = service.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "SUBMITTED"
    assert execution.calls == 1


def test_mt5_confirmation_recalculates_protection_with_current_price(
    mt5_assisted_settings, mt5_assisted_factory
):
    broker = FakeBroker()
    execution = FakeExecution()
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        broker,
        execution,
        mt5_assisted_settings,
    )
    proposal = service.prepare(buy_signal())
    broker.ask = 100.2
    result = service.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "SUBMITTED"
    assert execution.calls == 1
    assert execution.request.price == 100.2
    assert execution.request.stop_loss > proposal.stop_loss
    assert execution.request.take_profit > proposal.take_profit


def test_mt5_confirmation_still_blocks_excessive_price_change(
    mt5_assisted_settings, mt5_assisted_factory
):
    broker = FakeBroker()
    execution = FakeExecution()
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        broker,
        execution,
        mt5_assisted_settings,
    )
    proposal = service.prepare(buy_signal())
    broker.ask = 101.0
    result = service.confirm(proposal.id, proposal.confirmation_phrase)
    assert result.status == "STALE"
    assert execution.calls == 0


def test_mt5_existing_position_blocks_new_proposal(
    mt5_assisted_settings, mt5_assisted_factory
):
    broker = FakeBroker()
    broker.positions = [{"ticket": 1}]
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        broker,
        FakeExecution(),
        mt5_assisted_settings,
    )
    proposal = service.prepare(buy_signal())
    assert proposal.status == "BLOCKED"
    assert "posición" in proposal.reason


def test_demo_sizing_uses_lower_of_equity_and_configured_capital(
    mt5_assisted_settings, mt5_assisted_factory
):
    broker = FakeBroker()
    assert broker.snapshot.account.equity == 10_000
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        broker,
        FakeExecution(),
        mt5_assisted_settings,
    )
    proposal = service.prepare(buy_signal())
    assert proposal.status == "PREPARED"
    operating_capital = min(
        broker.snapshot.account.equity,
        mt5_assisted_settings.mt5.demo_operating_capital,
    )
    assert proposal.risk_dollars <= operating_capital * 0.005
    assert proposal.notional <= operating_capital * 0.25


def test_demo_daily_loss_limit_uses_operating_capital_not_large_demo_balance(
    mt5_assisted_settings, mt5_assisted_factory
):
    broker = FakeBroker()
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        broker,
        FakeExecution(),
        mt5_assisted_settings,
    )
    assert service._daily_risk_allows(10_000, 50)
    assert not service._daily_risk_allows(9_998.99, 50)


def test_professional_mt5_signal_uses_automatic_threshold(
    mt5_assisted_settings, mt5_assisted_factory
):
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        FakeBroker(),
        FakeExecution(),
        mt5_assisted_settings,
    )
    professional = buy_signal().model_copy(
        update={"score": 70, "source": "professional_multi_factor"}
    )
    assert service.prepare(professional).status == "PREPARED"


def test_manual_signal_keeps_general_strategy_threshold(
    mt5_assisted_settings, mt5_assisted_factory
):
    service = Mt5DemoAssistedService(
        mt5_assisted_factory,
        FakeBroker(),
        FakeExecution(),
        mt5_assisted_settings,
    )
    manual = buy_signal().model_copy(
        update={"score": 70, "source": "manual"}
    )
    proposal = service.prepare(manual)
    assert proposal.status == "BLOCKED"
    assert "puntuaci" in proposal.reason
