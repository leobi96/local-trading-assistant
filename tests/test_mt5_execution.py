import pytest

from local_trading_assistant.core.enums import OrderStatus
from local_trading_assistant.core.exceptions import (
    ConfigurationError,
    ExecutionHaltedError,
)
from local_trading_assistant.mt5.execution_engine import (
    MT5_DEMO_RESUME_CONFIRMATION,
    Mt5DemoExecutionEngine,
)
from local_trading_assistant.mt5.execution_models import Mt5OrderRequest
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class Constants:
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_PLACED = 10008
    TRADE_RETCODE_DONE_PARTIAL = 10010
    ORDER_STATE_FILLED = 4
    ORDER_STATE_CANCELED = 2
    ORDER_STATE_STARTED = 0
    ORDER_STATE_PLACED = 1
    ORDER_STATE_PARTIAL = 3


class FakeBroker:
    def __init__(self):
        self.check_result = {"retcode": 0, "comment": "Done"}
        self.send_result = {
            "retcode": 10009,
            "order": 123,
            "volume": 0.1,
            "price": 100,
            "comment": "Done",
        }
        self.send_calls = 0
        self.raise_after_send = False
        self.remote = {"state": 4}

    def order_check(self, request):
        assert request.stop_loss > 0
        assert request.take_profit > request.price
        return self.check_result

    def order_send(self, request):
        self.send_calls += 1
        if self.raise_after_send:
            raise RuntimeError("network")
        return self.send_result

    def find_ticket(self, ticket):
        return self.remote

    def _mt5(self):
        return Constants()


@pytest.fixture
def mt5_execution_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def request(client_order_id="mt5-order-1"):
    return Mt5OrderRequest(
        client_order_id=client_order_id,
        symbol="BTCUSD",
        volume=0.1,
        price=100,
        stop_loss=98,
        take_profit=103,
    )


def test_mt5_execution_is_disabled_by_default(settings, mt5_execution_factory):
    disabled = settings.mt5.model_copy(
        update={"demo_execution_enabled": False}
    )
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, FakeBroker(), disabled
    )
    with pytest.raises(ConfigurationError, match="desactivada"):
        engine.submit(request())


def test_order_check_rejection_never_calls_order_send(
    settings, mt5_execution_factory
):
    configured = settings.mt5.model_copy(
        update={"enabled": True, "demo_execution_enabled": True}
    )
    broker = FakeBroker()
    broker.check_result = {"retcode": 10013, "comment": "Invalid volume"}
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, broker, configured
    )
    result = engine.submit(request())
    assert result.status == OrderStatus.REJECTED.value
    assert broker.send_calls == 0


def test_mt5_order_has_stop_and_is_sent_exactly_once(
    settings, mt5_execution_factory
):
    configured = settings.mt5.model_copy(
        update={"enabled": True, "demo_execution_enabled": True}
    )
    broker = FakeBroker()
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, broker, configured
    )
    first = engine.submit(request())
    duplicate = engine.submit(request())
    assert first.status == OrderStatus.FILLED.value
    assert duplicate.status == OrderStatus.FILLED.value
    assert broker.send_calls == 1


def test_unknown_after_send_halts_and_never_retries(
    settings, mt5_execution_factory
):
    configured = settings.mt5.model_copy(
        update={"enabled": True, "demo_execution_enabled": True}
    )
    broker = FakeBroker()
    broker.raise_after_send = True
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, broker, configured
    )
    result = engine.submit(request())
    assert result.status == OrderStatus.UNKNOWN.value
    assert engine.state()["halted"]
    duplicate = engine.submit(request())
    assert duplicate.status == OrderStatus.UNKNOWN.value
    assert broker.send_calls == 1


def test_mt5_emergency_blocks_orders_and_requires_exact_resume_phrase(
    settings, mt5_execution_factory
):
    configured = settings.mt5.model_copy(
        update={"enabled": True, "demo_execution_enabled": True}
    )
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, FakeBroker(), configured
    )
    engine.emergency_stop()
    with pytest.raises(ExecutionHaltedError, match="detenida"):
        engine.submit(request())
    assert not engine.resume("reanudar")
    assert engine.resume(MT5_DEMO_RESUME_CONFIRMATION)


def test_mt5_real_execution_flag_is_rejected(
    settings, mt5_execution_factory
):
    configured = settings.mt5.model_copy(
        update={
            "enabled": True,
            "demo_execution_enabled": True,
            "allow_real_trading": True,
        }
    )
    engine = Mt5DemoExecutionEngine(
        mt5_execution_factory, FakeBroker(), configured
    )
    with pytest.raises(ConfigurationError, match="real"):
        engine.submit(request())
