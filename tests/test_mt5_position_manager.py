from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.mt5.position_manager import (
    Mt5DemoPositionManager,
)
from local_trading_assistant.mt5.demo_broker import Mt5DemoBroker
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class Constants:
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    TRADE_RETCODE_DONE = 10009


class FakeNativeModule:
    TRADE_ACTION_SLTP = 6
    TRADE_ACTION_DEAL = 1
    ORDER_TYPE_SELL = 1
    ORDER_TIME_GTC = 0
    TRADE_RETCODE_DONE = 10009

    def __init__(self):
        self.checked = []
        self.sent = []

    def order_check(self, request):
        self.checked.append(request)
        return {"retcode": 0, "comment": "Done"}

    def order_send(self, request):
        self.sent.append(request)
        return {"retcode": 10009, "comment": "Done"}


class FakeBroker:
    def __init__(self):
        self.position = {
            "ticket": 123,
            "symbol": "EURUSD",
            "type": 0,
            "price_open": 100.0,
            "volume": 0.1,
            "sl": 98.0,
            "tp": 106.0,
            "magic": 26072301,
        }
        self.bid = 101.0
        self.modify_calls = []
        self.close_calls = []
        self.modify_result = {
            "stage": "SEND",
            "retcode": 10009,
            "comment": "Done",
        }
        self.close_result = {
            "stage": "SEND",
            "retcode": 10009,
            "comment": "Done",
        }
        self.raise_on_close = False

    def _mt5(self):
        return Constants()

    def open_positions(self):
        return [self.position] if self.position else []

    def ticker(self, symbol):
        return {"bid": self.bid, "ask": self.bid + 0.02, "last": self.bid}

    def constraints(self, symbol):
        return {
            "point": 0.01,
            "minimum_stop_points": 5,
            "price_precision": 2,
        }

    def modify_position_stop(self, **request):
        self.modify_calls.append(request)
        if self.modify_result.get("stage") == "SEND":
            self.position["sl"] = request["stop_loss"]
        return self.modify_result

    def close_long_position(self, **request):
        self.close_calls.append(request)
        if self.raise_on_close:
            raise RuntimeError("connection lost")
        if self.close_result.get("stage") == "SEND":
            self.position = None
        return self.close_result


class FakeExecution:
    def __init__(self):
        self.halted = False
        self.reason = ""

    def halt(self, reason):
        self.halted = True
        self.reason = reason


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, title, body, review_url):
        self.messages.append((title, body, review_url))


@pytest.fixture
def manager_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def analysis(
    action=SignalAction.HOLD,
    *,
    bullish=0,
    bearish=0,
    quality=100,
    atr=1,
):
    return SimpleNamespace(
        symbol="EURUSD",
        action=action,
        bullish_score=bullish,
        bearish_score=bearish,
        quality_score=quality,
        indicators={"atr": atr},
        timestamp=datetime.now(timezone.utc),
    )


def report(item=None):
    return ProfessionalScanReport(analyses=[item or analysis()])


def test_position_is_only_monitored_before_one_r(
    settings, manager_factory
):
    broker = FakeBroker()
    result = Mt5DemoPositionManager(manager_factory, settings).manage(
        report(),
        broker=broker,
        execution=FakeExecution(),
    )
    assert result["action"] == "POSITION_MONITORED"
    assert broker.modify_calls == []


def test_break_even_and_trailing_only_raise_the_stop(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.bid = 104
    manager = Mt5DemoPositionManager(manager_factory, settings)
    first = manager.manage(
        report(),
        broker=broker,
        execution=FakeExecution(),
    )
    assert first["action"] == "STOP_RAISED"
    raised_stop = broker.modify_calls[0]["stop_loss"]
    assert raised_stop >= 100
    broker.bid = 103
    second = manager.manage(
        report(),
        broker=broker,
        execution=FakeExecution(),
    )
    assert second["action"] == "POSITION_MONITORED"
    assert len(broker.modify_calls) == 1
    assert manager.active_state()["current_stop"] == raised_stop


def test_remote_stop_cannot_be_widened_after_it_was_protected(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.bid = 104
    manager = Mt5DemoPositionManager(manager_factory, settings)
    manager.manage(
        report(), broker=broker, execution=FakeExecution()
    )
    broker.position["sl"] = 99
    execution = FakeExecution()
    with pytest.raises(ConfigurationError, match="ampliar"):
        manager.manage(
            report(), broker=broker, execution=execution
        )
    assert execution.halted


def test_confirmed_sell_closes_long_without_opening_a_short(
    settings, manager_factory
):
    broker = FakeBroker()
    notifier = FakeNotifier()
    result = Mt5DemoPositionManager(manager_factory, settings).manage(
        report(analysis(SignalAction.SELL, bearish=80, quality=90)),
        broker=broker,
        execution=FakeExecution(),
        notifier=notifier,
    )
    assert result["action"] == "LONG_CLOSED"
    assert len(broker.close_calls) == 1
    assert broker.close_calls[0]["ticket"] == "123"
    assert broker.position is None
    assert "No se abrió una venta en corto" in notifier.messages[0][1]


def test_remote_stop_or_take_profit_close_reports_mt5_result(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.closed_position_result = lambda ticket: {
        "realized_profit": 18.25,
        "exit_price": 106.0,
    }
    manager = Mt5DemoPositionManager(manager_factory, settings)
    manager.manage(
        report(),
        broker=broker,
        execution=FakeExecution(),
    )
    broker.position = None
    result = manager.manage(
        report(),
        broker=broker,
        execution=FakeExecution(),
    )
    assert result["action"] == "POSITION_CLOSED_REMOTE"
    assert result["realized_profit"] == 18.25
    assert result["ticket"] == "123"
    assert "Take profit" in result["reason"]


def test_weak_sell_does_not_close_the_long(settings, manager_factory):
    broker = FakeBroker()
    result = Mt5DemoPositionManager(manager_factory, settings).manage(
        report(analysis(SignalAction.SELL, bearish=55, quality=90)),
        broker=broker,
        execution=FakeExecution(),
    )
    assert result["action"] == "POSITION_MONITORED"
    assert broker.close_calls == []


def test_unknown_close_halts_and_is_never_resent(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.raise_on_close = True
    execution = FakeExecution()
    manager = Mt5DemoPositionManager(manager_factory, settings)
    bearish = report(
        analysis(SignalAction.SELL, bearish=80, quality=90)
    )
    with pytest.raises(ConfigurationError, match="no se enviará otro cierre"):
        manager.manage(
            bearish, broker=broker, execution=execution
        )
    assert execution.halted
    repeated = manager.manage(
        bearish, broker=broker, execution=execution
    )
    assert repeated["action"] == "CLOSE_ALREADY_REQUESTED"
    assert len(broker.close_calls) == 1


def test_short_or_position_without_stop_halts_management(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.position["type"] = Constants.POSITION_TYPE_SELL
    execution = FakeExecution()
    manager = Mt5DemoPositionManager(manager_factory, settings)
    with pytest.raises(ConfigurationError, match="corta"):
        manager.manage(
            report(), broker=broker, execution=execution
        )
    assert execution.halted

    broker.position["type"] = Constants.POSITION_TYPE_BUY
    broker.position["sl"] = 0
    with pytest.raises(ConfigurationError, match="stop loss"):
        manager.manage(
            report(), broker=broker, execution=execution
        )
    broker.position["sl"] = 98
    broker.position["tp"] = 0
    with pytest.raises(ConfigurationError, match="take profit"):
        manager.manage(
            report(), broker=broker, execution=execution
        )


def test_external_manual_position_is_never_modified(
    settings, manager_factory
):
    broker = FakeBroker()
    broker.position["magic"] = 0
    execution = FakeExecution()
    with pytest.raises(ConfigurationError, match="no fue creada"):
        Mt5DemoPositionManager(manager_factory, settings).manage(
            report(), broker=broker, execution=execution
        )
    assert execution.halted
    assert broker.modify_calls == []
    assert broker.close_calls == []


def test_broker_closes_only_the_identified_long_position(settings):
    native = FakeNativeModule()
    broker = Mt5DemoBroker(settings.mt5, native)
    result = broker.close_long_position(
        ticket="123",
        symbol="EURUSD",
        volume=0.1,
        bid=1.1,
    )
    assert result["retcode"] == 10009
    assert native.sent[0]["position"] == 123
    assert native.sent[0]["type"] == native.ORDER_TYPE_SELL
    assert native.sent[0]["volume"] == 0.1


def test_broker_modifies_only_stop_and_take_profit(settings):
    native = FakeNativeModule()
    broker = Mt5DemoBroker(settings.mt5, native)
    result = broker.modify_position_stop(
        ticket="123",
        symbol="EURUSD",
        stop_loss=1.05,
        take_profit=1.2,
    )
    assert result["retcode"] == 10009
    assert native.sent[0]["action"] == native.TRADE_ACTION_SLTP
    assert native.sent[0]["position"] == 123
    assert "volume" not in native.sent[0]
