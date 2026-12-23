from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from local_trading_assistant.analysis.models import (
    MarketRegime,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.mt5.automatic_controller import (
    MT5_AUTOMATIC_RECOVERY_PHRASE,
    MT5_AUTOMATIC_UNLOCK_PHRASE,
    Mt5AutomaticController,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.models import Mt5AutomationStateRecord


class FakeBroker:
    def __init__(self):
        self.positions = []

    def open_positions(self):
        return self.positions


class FakeExecution:
    def __init__(self):
        self.halted = False

    def state(self):
        return {"halted": self.halted, "reason": ""}

    def resume(self, phrase):
        if phrase != "REANUDAR MT5 DEMO":
            return False
        self.halted = False
        return True


class FakeAssisted:
    def __init__(self, final_status="SUBMITTED"):
        self.prepare_calls = 0
        self.confirm_calls = 0
        self.final_status = final_status

    def prepare(self, signal, now=None):
        self.prepare_calls += 1
        return SimpleNamespace(
            id="proposal-auto",
            status="PREPARED",
            reason="",
            confirmation_phrase="CONFIRM",
        )

    def confirm(self, proposal_id, phrase, now=None):
        self.confirm_calls += 1
        return SimpleNamespace(
            id=proposal_id,
            status=self.final_status,
            reason="dudosa" if self.final_status == "UNKNOWN" else "",
            order_status="FILLED" if self.final_status == "SUBMITTED" else "UNKNOWN",
            volume=0.1,
            stop_loss=98,
            take_profit=103,
        )


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, title, body, review_url):
        self.messages.append((title, body, review_url))


@pytest.fixture
def mt5_auto_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def analysis(
    action=SignalAction.BUY,
    timestamp=None,
    *,
    symbol="ETHUSD",
    bullish=None,
):
    timestamp = timestamp or datetime.now(timezone.utc)
    return ProfessionalAnalysis(
        symbol=symbol,
        category="cripto_cfd",
        timeframe="15m",
        timestamp=timestamp,
        price=100,
        action=action,
        bullish_score=(
            bullish
            if bullish is not None
            else (80 if action == SignalAction.BUY else 10)
        ),
        bearish_score=10,
        quality_score=90,
        confidence=0.8,
        regime=MarketRegime.TREND_UP,
        statistics={"atr_percent": 0.01},
        indicators={"atr": 2},
        reasons=["test"],
        warnings=[],
        execution_eligible=action == SignalAction.BUY,
    )


def report(*items):
    return ProfessionalScanReport(analyses=list(items))


def armed_controller(settings, factory):
    controller = Mt5AutomaticController(factory, settings)
    result = controller.unlock(MT5_AUTOMATIC_UNLOCK_PHRASE)
    assert result["armed"]
    return controller


def test_mt5_automatic_requires_exact_manual_unlock(
    settings, mt5_auto_factory
):
    controller = Mt5AutomaticController(mt5_auto_factory, settings)
    assert not controller.status()["armed"]
    assert not controller.unlock("activar")["armed"]
    assert controller.unlock(MT5_AUTOMATIC_UNLOCK_PHRASE)["armed"]


def test_hold_scan_never_creates_proposal(settings, mt5_auto_factory):
    controller = armed_controller(settings, mt5_auto_factory)
    assisted = FakeAssisted()
    result = controller.process_report(
        report(analysis(SignalAction.HOLD)),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
    )
    assert result["action"] == "HOLD"
    assert assisted.prepare_calls == 0


def test_buy_is_prepared_confirmed_and_notified_once(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    assisted = FakeAssisted()
    notifier = FakeNotifier()
    current = analysis()
    first = controller.process_report(
        report(current),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=notifier,
    )
    duplicate = controller.process_report(
        report(current),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=notifier,
    )
    assert first["action"] == "SUBMITTED"
    assert duplicate["action"] == "DUPLICATE_BAR"
    assert assisted.prepare_calls == 1
    assert assisted.confirm_calls == 1
    assert len(notifier.messages) == 1


def test_blocked_best_candidate_falls_back_to_next_viable_candidate(
    settings, mt5_auto_factory
):
    class SelectiveAssisted(FakeAssisted):
        def prepare(self, signal, now=None):
            self.prepare_calls += 1
            if signal.symbol == "BTCUSD":
                return SimpleNamespace(
                    id="blocked",
                    status="BLOCKED",
                    reason="NO OPERAR: lote mínimo incompatible.",
                    confirmation_phrase="",
                )
            return SimpleNamespace(
                id="proposal-auto",
                status="PREPARED",
                reason="",
                confirmation_phrase="CONFIRM",
            )

    controller = armed_controller(settings, mt5_auto_factory)
    assisted = SelectiveAssisted()
    current_report = report(
        analysis(symbol="BTCUSD", bullish=95),
        analysis(symbol="ETHUSD", bullish=80),
    )
    result = controller.process_report(
        current_report,
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
    )
    duplicate = controller.process_report(
        current_report,
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
    )
    assert result["action"] == "SUBMITTED"
    assert result["symbol"] == "ETHUSD"
    assert result["skipped_candidates"][0]["symbol"] == "BTCUSD"
    assert assisted.prepare_calls == 2
    assert assisted.confirm_calls == 1
    assert duplicate["action"] == "DUPLICATE_BAR"
    assert assisted.prepare_calls == 2


def test_capital_incompatible_buy_is_not_prepared(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    assisted = FakeAssisted()
    result = controller.process_report(
        report(analysis(symbol="XAGUSD", bullish=85)),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
        capital_eligibility={
            "XAGUSD": SimpleNamespace(
                affordable=False,
                minimum_notional=2882.50,
                maximum_notional=750.0,
                required_capital=11530.0,
                reason="El lote mínimo supera el límite.",
            )
        },
    )
    assert result["action"] == "CAPITAL_BLOCKED"
    assert result["symbol"] == "XAGUSD"
    assert assisted.prepare_calls == 0
    assert "No se aumentó el riesgo" in result["reason"]


def test_repeated_capital_block_is_suppressed_for_same_candle(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    assisted = FakeAssisted()
    candidate = analysis(symbol="XAGUSD", bullish=85)
    capital = {
        "XAGUSD": SimpleNamespace(
            affordable=False,
            minimum_notional=2882.50,
            maximum_notional=750.0,
            required_capital=11530.0,
            reason="El lote mínimo supera el límite.",
        )
    }
    first = controller.process_report(
        report(candidate),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
        capital_eligibility=capital,
    )
    second = controller.process_report(
        report(candidate),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
        capital_eligibility=capital,
    )

    assert first["action"] == "CAPITAL_BLOCKED"
    assert second["action"] == "HOLD"
    assert second["suppressed_capital_block"] is True
    assert assisted.prepare_calls == 0


def test_dynamic_priority_selects_evidence_first(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    result = controller.process_report(
        report(
            analysis(symbol="EURUSD", bullish=95),
            analysis(symbol="US500", bullish=75),
        ),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=FakeAssisted(),
        notifier=FakeNotifier(),
        candidate_priority={"EURUSD": 2, "US500": 4},
    )

    assert result["action"] == "SUBMITTED"
    assert result["symbol"] == "US500"


def test_expired_seven_day_authorization_is_identified(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    now = datetime.now(timezone.utc)
    with mt5_auto_factory.begin() as session:
        state = session.get(Mt5AutomationStateRecord, 1)
        state.unlocked_at = now - timedelta(minutes=10081)
    status = controller.status(now=now)
    assert not status["armed"]
    assert "caducó" in status["reason"]


def test_global_open_position_blocks_every_new_entry(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    broker = FakeBroker()
    broker.positions = [{"symbol": "XAUUSD"}]
    assisted = FakeAssisted()
    result = controller.process_report(
        report(analysis()),
        broker=broker,
        execution=FakeExecution(),
        assisted=assisted,
        notifier=FakeNotifier(),
    )
    assert result["action"] == "POSITION_OPEN"
    assert assisted.prepare_calls == 0


def test_unknown_order_requests_help_and_disarms(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    notifier = FakeNotifier()
    result = controller.process_report(
        report(analysis()),
        broker=FakeBroker(),
        execution=FakeExecution(),
        assisted=FakeAssisted(final_status="UNKNOWN"),
        notifier=notifier,
    )
    assert result["action"] == "ASSISTANCE_REQUIRED"
    status = controller.status()
    assert not status["armed"]
    assert status["emergency_stop"]
    assert status["assistance_required"]
    assert "AYUDA HUMANA" in notifier.messages[-1][0]


def test_manual_emergency_needs_recovery_and_new_unlock(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    controller.emergency_stop()
    assert not controller.recover("wrong")
    assert controller.recover(MT5_AUTOMATIC_RECOVERY_PHRASE)
    assert not controller.status()["armed"]


def test_reconciled_recovery_resumes_both_engines(
    settings, mt5_auto_factory
):
    controller = armed_controller(settings, mt5_auto_factory)
    controller.emergency_stop("test")
    execution = FakeExecution()
    execution.halted = True
    broker = FakeBroker()

    wrong = controller.recover_reconciled(
        "wrong", broker=broker, execution=execution
    )
    assert not wrong["recovered"]
    assert execution.halted

    broker.positions = [{"ticket": 1}]
    blocked = controller.recover_reconciled(
        MT5_AUTOMATIC_RECOVERY_PHRASE,
        broker=broker,
        execution=execution,
    )
    assert not blocked["recovered"]
    assert execution.halted

    broker.positions = []
    recovered = controller.recover_reconciled(
        MT5_AUTOMATIC_RECOVERY_PHRASE,
        broker=broker,
        execution=execution,
    )
    assert recovered["recovered"]
    assert not execution.halted
    assert not controller.status()["emergency_stop"]
    assert not controller.status()["armed"]
