from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import Mt5ConnectionError
from local_trading_assistant.mt5 import automatic_worker
from local_trading_assistant.mt5.automatic_worker import (
    _execute_cycle,
    _persist_safety_latch,
    _with_report,
    run_armed_cycle,
)
from local_trading_assistant.storage.models import (
    Mt5AutomationStateRecord,
    Mt5ManagedPositionRecord,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import (
    Mt5CycleEventRepository,
)


def _factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def test_cycle_repository_preserves_latest_decision_and_history():
    factory = _factory()
    repository = Mt5CycleEventRepository(factory)
    started = datetime.now(timezone.utc)
    repository.record(
        started_at=started,
        completed_at=started + timedelta(seconds=1),
        result={"action": "HOLD", "reason": "No viable"},
    )
    repository.record(
        started_at=started + timedelta(minutes=1),
        completed_at=started + timedelta(minutes=1, seconds=2),
        result={
            "action": "SUBMITTED",
            "symbol": "EURUSD",
            "proposal_id": "test",
        },
    )
    latest = repository.latest()
    assert latest["action"] == "SUBMITTED"
    assert latest["symbol"] == "EURUSD"
    assert "Compra demo" in latest["reason"]
    assert [item["action"] for item in repository.recent()] == [
        "SUBMITTED",
        "HOLD",
    ]


def test_capital_block_with_nested_datetime_is_persisted_safely(
    settings, monkeypatch
):
    factory = _factory()
    timestamp = datetime(2026, 7, 31, 4, 50, tzinfo=timezone.utc)
    monkeypatch.setattr(
        automatic_worker,
        "_execute_cycle",
        lambda *args, **kwargs: {
            "action": "CAPITAL_BLOCKED",
            "symbol": "US30",
            "reason": "Lote mínimo incompatible.",
            "capital_blocked_candidates": [
                {"symbol": "US30", "timestamp": timestamp}
            ],
        },
    )
    mobile = SimpleNamespace(publish_cycle=lambda *args, **kwargs: None)

    result = run_armed_cycle(
        settings, factory, mobile_notifier=mobile
    )
    latest = Mt5CycleEventRepository(factory).latest()

    assert result["action"] == "CAPITAL_BLOCKED"
    assert latest["action"] == "CAPITAL_BLOCKED"
    assert latest["details"]["capital_blocked_candidates"][0][
        "timestamp"
    ] == timestamp.isoformat()


def test_cycle_repository_reports_realized_profit_per_ticket():
    factory = _factory()
    repository = Mt5CycleEventRepository(factory)
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        session.add(
            Mt5ManagedPositionRecord(
                ticket="12345",
                symbol="US500",
                entry_price=7400,
                volume=0.1,
                initial_stop=7380,
                current_stop=7401,
                take_profit=7430,
                highest_price=7431,
                status="CLOSED",
            )
        )
    repository.record(
        started_at=now,
        completed_at=now + timedelta(seconds=1),
        result={
            "action": "POSITION_CLOSED_REMOTE",
            "symbol": "US500",
            "ticket": "12345",
            "exit_price": 7430,
            "realized_profit": 3.27,
            "reason": "Take profit confirmado.",
        },
    )

    trades = repository.closed_trades()
    summary = repository.realized_pnl_summary()

    assert trades[0]["ticket"] == "12345"
    assert trades[0]["entry_price"] == 7400
    assert trades[0]["exit_price"] == 7430
    assert trades[0]["realized_profit"] == 3.27
    assert summary == {
        "closed_trades": 1,
        "wins": 1,
        "losses": 0,
        "realized_profit": 3.27,
    }


def test_locked_worker_cycle_is_visible_without_connecting_mt5(settings):
    factory = _factory()
    mobile = SimpleNamespace(publish_cycle=lambda *args, **kwargs: None)
    result = run_armed_cycle(settings, factory, mobile_notifier=mobile)
    latest = Mt5CycleEventRepository(factory).latest()
    assert result["action"] == "LOCKED"
    assert latest["action"] == "LOCKED"
    assert latest["details"]["action"] == "LOCKED"


def test_report_summary_contains_best_analysis_for_live_screen():
    best = SimpleNamespace(
        symbol="XAUUSD",
        category="metales",
        timeframe="15m",
        timestamp=datetime.now(timezone.utc),
        price=2000,
        action=SignalAction.HOLD,
        bullish_score=60,
        bearish_score=10,
        quality_score=90,
        confidence=0.5,
        regime=SimpleNamespace(value="TREND_UP"),
        patterns=[],
        reasons=["trend"],
        warnings=["hold"],
    )
    report = ProfessionalScanReport(
        analyses=[best],
        errors={"BAD": "unavailable"},
        time_integrity={
            "status": "SYNCHRONIZED",
            "server_offset_hours": 3,
        },
    )
    result = _with_report(
        {"action": "HOLD"},
        report,
        shadow_evaluation={
            "enabled": True,
            "pending": 2,
            "resolved": 1,
        },
        staged_setup={
            "enabled": True,
            "armed": 1,
            "triggered": 0,
        },
    )
    assert result["evaluated_instruments"] == 1
    assert result["read_errors"] == 1
    assert result["best_analysis"]["symbol"] == "XAUUSD"
    assert result["time_integrity"]["server_offset_hours"] == 3
    assert result["shadow_evaluation"]["pending"] == 2
    assert result["staged_setup"]["armed"] == 1
    assert result["read_error_details"] == {"BAD": "unavailable"}


def test_cycle_health_distinguishes_hold_from_stopped_worker():
    factory = _factory()
    repository = Mt5CycleEventRepository(factory)
    now = datetime.now(timezone.utc)
    for index, action in enumerate(["HOLD", "HOLD", "LOCKED", "ERROR"]):
        repository.record(
            started_at=now + timedelta(seconds=index),
            completed_at=now + timedelta(seconds=index + 1),
            result={
                "action": action,
                "reason": (
                    "Error del worker: prueba"
                    if action in {"LOCKED", "ERROR"}
                    else "Sin señal"
                ),
            },
        )

    health = repository.health_summary()

    assert health["cycles"] == 4
    assert health["active_cycles"] == 2
    assert health["stopped_cycles"] == 2
    assert health["error_cycles"] == 2
    assert health["active_rate"] == 0.5


def test_expired_authorization_cycle_is_visible_without_scanning(settings):
    factory = _factory()
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        session.add(
            Mt5AutomationStateRecord(
                id=1,
                armed=True,
                emergency_stop=False,
                assistance_required=False,
                reason="Activo",
                unlocked_at=now - timedelta(minutes=10081),
                entries_today=0,
                entry_date_utc=now.date().isoformat(),
            )
        )
    mobile_calls = []
    mobile = SimpleNamespace(
        publish_cycle=lambda event_id, result: mobile_calls.append(
            (event_id, result)
        )
    )
    result = run_armed_cycle(
        settings, factory, mobile_notifier=mobile
    )
    assert result["action"] == "AUTHORIZATION_EXPIRED"
    assert mobile_calls[0][1]["action"] == "AUTHORIZATION_EXPIRED"


def test_preflight_mt5_connection_error_retries_without_disarming(
    settings, monkeypatch
):
    factory = _factory()
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        session.add(
            Mt5AutomationStateRecord(
                id=1,
                armed=True,
                emergency_stop=False,
                assistance_required=False,
                reason="Activo",
                unlocked_at=now,
                entries_today=0,
                entry_date_utc=now.date().isoformat(),
            )
        )

    def disconnected_scan(_self):
        raise Mt5ConnectionError("IPC timeout")

    monkeypatch.setattr(
        automatic_worker.Mt5ProfessionalScanner,
        "scan",
        disconnected_scan,
    )
    result = _execute_cycle(settings, factory)
    assert result["action"] == "CONNECTION_RETRY"
    assert "No se envió ninguna orden" in result["reason"]
    with factory() as session:
        state = session.get(Mt5AutomationStateRecord, 1)
        assert state.armed is True
        assert state.assistance_required is False
        assert state.emergency_stop is False


def test_unexpected_scanner_error_is_a_bounded_preorder_retry(
    settings, monkeypatch
):
    factory = _factory()
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        session.add(
            Mt5AutomationStateRecord(
                id=1,
                armed=True,
                emergency_stop=False,
                assistance_required=False,
                reason="Activo",
                unlocked_at=now,
                entries_today=0,
                entry_date_utc=now.date().isoformat(),
            )
        )

    def broken_scan(_self):
        raise ValueError("indicador inconsistente")

    monkeypatch.setattr(
        automatic_worker.Mt5ProfessionalScanner,
        "scan",
        broken_scan,
    )
    result = _execute_cycle(settings, factory)

    assert result["action"] == "PREORDER_RETRY"
    assert result["order_was_sent"] is False
    with factory() as session:
        state = session.get(Mt5AutomationStateRecord, 1)
        assert state.armed is True
        assert state.assistance_required is False


def test_three_preorder_errors_request_assistance(settings, monkeypatch):
    factory = _factory()
    monkeypatch.setattr(
        automatic_worker,
        "_execute_cycle",
        lambda *args, **kwargs: {
            "action": "PREORDER_RETRY",
            "reason": "fallo antes de orden",
            "order_was_sent": False,
        },
    )
    mobile = SimpleNamespace(publish_cycle=lambda *args, **kwargs: None)
    notifier = SimpleNamespace(send=lambda *args, **kwargs: None)
    runtime = {}

    first = run_armed_cycle(
        settings,
        factory,
        notifier=notifier,
        mobile_notifier=mobile,
        runtime_state=runtime,
    )
    second = run_armed_cycle(
        settings,
        factory,
        notifier=notifier,
        mobile_notifier=mobile,
        runtime_state=runtime,
    )
    third = run_armed_cycle(
        settings,
        factory,
        notifier=notifier,
        mobile_notifier=mobile,
        runtime_state=runtime,
    )

    assert first["action"] == "PREORDER_RETRY"
    assert first["consecutive_preorder_errors"] == 1
    assert second["consecutive_preorder_errors"] == 2
    assert third["action"] == "ASSISTANCE_REQUIRED"
    assert third["preorder_retry_limit_reached"] is True
    with factory() as session:
        state = session.get(Mt5AutomationStateRecord, 1)
        assert state.armed is False
        assert state.assistance_required is True
        assert state.emergency_stop is True


def test_failed_emergency_persistence_keeps_local_safety_latch():
    class FailingController:
        def require_assistance(self, reason):
            raise RuntimeError("database is locked")

    notifier = SimpleNamespace(send=lambda *args, **kwargs: None)

    assert not _persist_safety_latch(
        FailingController(), "fallo crítico", notifier
    )


def test_persisted_emergency_survives_notification_failure(settings):
    calls = []

    class Controller:
        def __init__(self):
            self.settings = settings

        def require_assistance(self, reason):
            calls.append(reason)

    notifier = SimpleNamespace(
        send=lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("toast unavailable")
        )
    )

    assert _persist_safety_latch(
        Controller(), "fallo crítico", notifier
    )
    assert calls == ["fallo crítico"]


def test_connection_outage_is_deduplicated_and_recovery_is_recorded(
    settings, monkeypatch
):
    factory = _factory()
    results = iter(
        [
            {"action": "CONNECTION_RETRY", "reason": "IPC timeout"},
            {"action": "CONNECTION_RETRY", "reason": "IPC timeout"},
            {"action": "HOLD", "reason": "Sin señal"},
        ]
    )
    monkeypatch.setattr(
        automatic_worker,
        "_execute_cycle",
        lambda *args, **kwargs: next(results),
    )
    mobile_calls = []
    mobile = SimpleNamespace(
        publish_cycle=lambda event_id, result: mobile_calls.append(
            (event_id, dict(result))
        )
    )
    runtime_state = {}
    first = run_armed_cycle(
        settings,
        factory,
        mobile_notifier=mobile,
        runtime_state=runtime_state,
    )
    second = run_armed_cycle(
        settings,
        factory,
        mobile_notifier=mobile,
        runtime_state=runtime_state,
    )
    third = run_armed_cycle(
        settings,
        factory,
        mobile_notifier=mobile,
        runtime_state=runtime_state,
    )
    assert first["outage_id"] == second["outage_id"]
    assert third["action"] == "HOLD"
    assert "connection_outage_id" not in runtime_state
    actions = [item[1]["action"] for item in mobile_calls]
    assert actions == [
        "CONNECTION_RETRY",
        "CONNECTION_RETRY",
        "CONNECTION_RECOVERED",
        "HOLD",
    ]
    assert [
        item["action"] for item in Mt5CycleEventRepository(factory).recent(4)
    ] == [
        "HOLD",
        "CONNECTION_RECOVERED",
        "CONNECTION_RETRY",
        "CONNECTION_RETRY",
    ]
