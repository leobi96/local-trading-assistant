from datetime import datetime, timedelta, timezone

import pytest

from local_trading_assistant.assisted.models import AssistedProposal
from local_trading_assistant.automatic.controller import (
    AUTOMATIC_RESET_PHRASE,
    AUTOMATIC_UNLOCK_PHRASE,
    AutomaticController,
)
from local_trading_assistant.automatic.models import ReadinessReport
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.models import AutomaticStateRecord


class FakeExecution:
    def __init__(self):
        self.halted = False
        self.emergency_calls = 0

    def state(self):
        return {"halted": self.halted, "reason": "halted" if self.halted else ""}

    def emergency_stop(self):
        self.emergency_calls += 1
        self.halted = True
        return {"halted": True, "cancelled": [], "uncertain": []}


class FakeAssisted:
    def __init__(self):
        self.prepare_calls = 0
        self.confirm_calls = 0

    def prepare(self, signal, now=None):
        self.prepare_calls += 1
        return proposal("PREPARED")

    def confirm(self, proposal_id, phrase, now=None):
        self.confirm_calls += 1
        return proposal("SUBMITTED")


def proposal(status):
    return AssistedProposal(
        id="proposal-test",
        status=status,
        symbol="BTC/USDT",
        side="BUY",
        quantity=0.1,
        entry_price=100,
        stop_loss=98,
        take_profit=103,
        risk_dollars=0.2,
        risk_percentage=0.002,
        estimated_fee=0.01,
        estimated_slippage=0.01,
        remaining_cash=90,
        reason="test",
        expires_at=datetime.now(timezone.utc),
        confirmation_phrase="CONFIRMAR PROPUESTA proposal-test",
        order_status="OPEN" if status == "SUBMITTED" else None,
    )


def signal():
    return TradingSignal(
        symbol="BTC/USDT",
        timeframe="15m",
        action=SignalAction.BUY,
        score=80,
        observed_price=100,
        timestamp=datetime.now(timezone.utc),
        indicators={"atr": 2},
        reasons_for=["test"],
        reasons_against=[],
        confidence=0.8,
        source="test",
    )


def ready(value=True):
    return ReadinessReport(ready=value, criteria=[])


@pytest.fixture
def automatic_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


@pytest.fixture
def armed_settings(settings):
    return settings.model_copy(
        update={
            "live_trading": True,
            "sandbox": settings.sandbox.model_copy(update={"enabled": True}),
            "assisted": settings.assisted.model_copy(update={"enabled": True}),
            "automatic": settings.automatic.model_copy(
                update={"enabled": True, "tests_approved": True}
            ),
        }
    )


def test_default_gates_prevent_unlock(settings, automatic_factory):
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), FakeExecution(), settings
    )
    result = controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())
    assert not result["unlocked"]
    assert not controller.status()["armed"]


def test_phrase_and_all_gates_are_required(armed_settings, automatic_factory):
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), FakeExecution(), armed_settings
    )
    assert not controller.unlock("wrong", ready())["unlocked"]
    assert not controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready(False))["unlocked"]
    assert controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())["unlocked"]
    assert controller.status()["armed"]


def test_unlocked_cycle_prepares_and_confirms_without_second_manual_phrase(
    armed_settings, automatic_factory
):
    assisted = FakeAssisted()
    controller = AutomaticController(
        automatic_factory, assisted, FakeExecution(), armed_settings
    )
    controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())
    result = controller.run_cycle(signal(), ready())
    assert result.status == "SUBMITTED"
    assert assisted.prepare_calls == 1
    assert assisted.confirm_calls == 1


def test_cycle_cooldown_prevents_rapid_duplicate_cycles(
    armed_settings, automatic_factory
):
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), FakeExecution(), armed_settings
    )
    now = datetime.now(timezone.utc)
    controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())
    controller.run_cycle(signal(), ready(), now=now)
    with pytest.raises(ConfigurationError, match="cooldown"):
        controller.run_cycle(signal(), ready(), now=now + timedelta(seconds=1))


def test_unlock_expires_and_requires_manual_unlock_again(
    armed_settings, automatic_factory
):
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), FakeExecution(), armed_settings
    )
    controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())
    with automatic_factory.begin() as session:
        state = session.get(AutomaticStateRecord, "sandbox")
        state.unlocked_at = datetime.now(timezone.utc) - timedelta(minutes=16)
    status = controller.status()
    assert not status["unlocked"]
    assert not status["armed"]
    assert "caduc" in status["reason"]


def test_emergency_locks_before_stopping_execution(
    armed_settings, automatic_factory
):
    execution = FakeExecution()
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), execution, armed_settings
    )
    controller.unlock(AUTOMATIC_UNLOCK_PHRASE, ready())
    controller.emergency_stop()
    assert not controller.status()["unlocked"]
    assert controller.status()["emergency_stop"]
    assert execution.emergency_calls == 1
    with pytest.raises(ConfigurationError):
        controller.run_cycle(signal(), ready())


def test_emergency_reset_requires_engine_recovery_and_new_unlock(
    armed_settings, automatic_factory
):
    execution = FakeExecution()
    controller = AutomaticController(
        automatic_factory, FakeAssisted(), execution, armed_settings
    )
    controller.emergency_stop()
    assert not controller.clear_emergency(AUTOMATIC_RESET_PHRASE)
    execution.halted = False
    assert not controller.clear_emergency("wrong")
    assert controller.clear_emergency(AUTOMATIC_RESET_PHRASE)
    assert not controller.status()["armed"]
