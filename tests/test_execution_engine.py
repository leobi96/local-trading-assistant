from __future__ import annotations

import pytest

from local_trading_assistant.core.exceptions import (
    ConfigurationError,
    ExecutionHaltedError,
    SandboxNetworkError,
    SandboxRejectedError,
)
from local_trading_assistant.execution.execution_engine import (
    SANDBOX_RESUME_CONFIRMATION,
    SandboxExecutionEngine,
)
from local_trading_assistant.execution.models import SandboxOrderRequest
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class FakeSandboxExchange:
    def __init__(self):
        self.create_calls = 0
        self.fetch_calls = 0
        self.open_orders = []
        self.create_response = {
            "id": "remote-1",
            "status": "open",
            "amount": 0.1,
            "filled": 0,
            "remaining": 0.1,
        }
        self.fetch_response = {
            "id": "remote-1",
            "status": "closed",
            "amount": 0.1,
            "filled": 0.1,
            "remaining": 0,
        }
        self.create_error = None
        self.fetch_errors_remaining = 0

    def fetch_balance(self):
        return {
            "free": {"USDT": 100, "BTC": 1},
            "used": {},
            "total": {"USDT": 100, "BTC": 1},
        }

    def fetch_market_constraints(self, symbol):
        return {
            "minimum_amount": 0.00001,
            "minimum_cost": 5,
            "amount_precision": 8,
            "price_precision": 2,
        }

    def create_limit_order(self, symbol, side, amount, price, client_order_id):
        self.create_calls += 1
        if self.create_error:
            raise self.create_error
        response = dict(self.create_response)
        response["amount"] = amount
        response["remaining"] = amount - float(response.get("filled") or 0)
        return response

    def fetch_order(self, exchange_order_id, symbol):
        self.fetch_calls += 1
        if self.fetch_errors_remaining:
            self.fetch_errors_remaining -= 1
            raise SandboxNetworkError("network")
        return dict(self.fetch_response)

    def fetch_open_orders(self, symbol=None):
        return list(self.open_orders)

    def cancel_order(self, exchange_order_id, symbol):
        return {
            "id": exchange_order_id,
            "status": "canceled",
            "amount": 0.1,
            "filled": 0,
            "remaining": 0.1,
        }


@pytest.fixture
def execution_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


@pytest.fixture
def enabled_sandbox(settings):
    return settings.sandbox.model_copy(
        update={"enabled": True, "maximum_test_order_quote": 25}
    )


def order(client_order_id="sandbox-test"):
    return SandboxOrderRequest(
        symbol="BTC/USDT",
        side="BUY",
        amount=0.1,
        price=100,
        client_order_id=client_order_id,
    )


def test_sandbox_is_disabled_by_default(settings, execution_factory):
    engine = SandboxExecutionEngine(
        execution_factory, FakeSandboxExchange(), settings.sandbox
    )
    with pytest.raises(ConfigurationError):
        engine.fetch_balance()


def test_duplicate_order_is_never_sent_twice(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    first = engine.submit_order(order())
    second = engine.submit_order(order())
    assert first.status == "OPEN"
    assert second.status == "OPEN"
    assert "duplicada" in second.message
    assert exchange.create_calls == 1


def test_unknown_create_state_halts_and_is_not_retried(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    exchange.create_error = SandboxNetworkError("timeout")
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    result = engine.submit_order(order())
    assert result.status == "UNKNOWN"
    assert engine.state()["halted"]
    repeated = engine.submit_order(order())
    assert repeated.status == "UNKNOWN"
    assert exchange.create_calls == 1
    with pytest.raises(ExecutionHaltedError):
        engine.submit_order(order("another"))


def test_partial_fill_is_preserved(execution_factory, enabled_sandbox):
    exchange = FakeSandboxExchange()
    exchange.create_response.update(
        {"filled": 0.04, "remaining": 0.06, "status": "open"}
    )
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    result = engine.submit_order(order())
    assert result.status == "PARTIALLY_FILLED"
    assert result.filled == pytest.approx(0.04)
    assert result.remaining == pytest.approx(0.06)


def test_rejected_order_does_not_halt(execution_factory, enabled_sandbox):
    exchange = FakeSandboxExchange()
    exchange.create_error = SandboxRejectedError("rejected")
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    result = engine.submit_order(order())
    assert result.status == "REJECTED"
    assert not engine.state()["halted"]


def test_balance_and_precision_are_checked_before_sending(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    with pytest.raises(ConfigurationError, match="precisión"):
        engine.submit_order(
            SandboxOrderRequest(
                symbol="BTC/USDT",
                side="BUY",
                amount=0.100000001,
                price=100,
                client_order_id="precision",
            )
        )
    with pytest.raises(ConfigurationError, match="ventas en corto"):
        engine.submit_order(
            SandboxOrderRequest(
                symbol="BTC/USDT",
                side="SELL",
                amount=2,
                price=10,
                client_order_id="short",
            )
        )
    assert exchange.create_calls == 0


def test_maximum_test_order_value_is_checked_before_sending(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    with pytest.raises(ConfigurationError, match="valor máximo"):
        engine.submit_order(
            SandboxOrderRequest(
                symbol="BTC/USDT",
                side="BUY",
                amount=0.3,
                price=100,
                client_order_id="too-large",
            )
        )
    assert exchange.create_calls == 0


def test_safe_order_query_retries_without_resubmitting(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    engine.submit_order(order())
    exchange.fetch_errors_remaining = 2
    confirmed = engine.confirm_order("sandbox-test")
    assert confirmed.status == "FILLED"
    assert exchange.fetch_calls == 3
    assert exchange.create_calls == 1


def test_cancel_order_updates_final_state(execution_factory, enabled_sandbox):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    engine.submit_order(order())
    result = engine.cancel_order("sandbox-test")
    assert result.status == "CANCELLED"


def test_remote_order_without_local_record_halts_reconciliation(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    exchange.open_orders = [{"id": "orphan", "status": "open", "amount": 1}]
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    result = engine.reconcile("BTC/USDT")
    assert not result["consistent"]
    assert engine.state()["halted"]


def test_resume_requires_confirmation_and_no_unknown_orders(
    execution_factory, enabled_sandbox
):
    engine = SandboxExecutionEngine(
        execution_factory, FakeSandboxExchange(), enabled_sandbox
    )
    engine.halt("manual")
    assert not engine.resume("wrong")
    assert engine.resume(SANDBOX_RESUME_CONFIRMATION)
    assert not engine.state()["halted"]


def test_unknown_order_prevents_manual_resume(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    exchange.create_error = SandboxNetworkError("timeout")
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    engine.submit_order(order())
    assert not engine.resume(SANDBOX_RESUME_CONFIRMATION)
    assert engine.state()["halted"]


def test_emergency_halts_before_cancelling_known_orders(
    execution_factory, enabled_sandbox
):
    exchange = FakeSandboxExchange()
    engine = SandboxExecutionEngine(execution_factory, exchange, enabled_sandbox)
    engine.submit_order(order())
    result = engine.emergency_stop()
    assert result["halted"]
    assert result["cancelled"] == ["sandbox-test"]
    assert not result["uncertain"]
    assert engine.state()["halted"]
    with pytest.raises(ExecutionHaltedError):
        engine.submit_order(order("after-emergency"))
