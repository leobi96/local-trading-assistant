from datetime import datetime, timedelta, timezone

from local_trading_assistant.automatic.readiness import ReadinessEvaluator
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.models import (
    BalanceRecord,
    ExecutionStateRecord,
    OrderRecord,
)


def factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def test_empty_history_is_not_ready(settings):
    report = ReadinessEvaluator(factory(), settings).evaluate()
    assert not report.ready
    failed = {item.key for item in report.criteria if not item.passed}
    assert {"paper_days", "paper_trades", "net_result", "expectancy", "tests", "sandbox"} <= failed


def test_all_objective_requirements_can_be_verified(settings):
    session_factory = factory()
    now = datetime.now(timezone.utc)
    with session_factory.begin() as session:
        session.add(
            BalanceRecord(
                mode="paper",
                currency="USDT",
                total=1000,
                available=1000,
                created_at=now - timedelta(days=31),
            )
        )
        session.add(
            BalanceRecord(
                mode="paper",
                currency="USDT",
                total=1100,
                available=1100,
                created_at=now,
            )
        )
        for index in range(100):
            session.add(
                OrderRecord(
                    client_order_id=f"paper-close-{index}",
                    status="EXECUTED",
                    payload={"side": "SELL", "net_pnl": 1.0},
                )
            )
        session.add(
            OrderRecord(
                client_order_id="sandbox-filled",
                status="FILLED",
                payload={"environment": "sandbox"},
            )
        )
        session.add(
            OrderRecord(
                client_order_id="sandbox-cancelled",
                status="CANCELLED",
                payload={"environment": "sandbox"},
            )
        )
        session.add(
            ExecutionStateRecord(
                environment="sandbox", halted=False, reason=""
            )
        )
    approved = settings.model_copy(
        update={
            "automatic": settings.automatic.model_copy(
                update={"tests_approved": True}
            )
        }
    )
    report = ReadinessEvaluator(session_factory, approved).evaluate(now=now)
    assert report.ready
    assert all(item.passed for item in report.criteria)


def test_unknown_sandbox_order_blocks_readiness(settings):
    session_factory = factory()
    with session_factory.begin() as session:
        session.add(
            OrderRecord(
                client_order_id="sandbox-unknown",
                status="UNKNOWN",
                payload={"environment": "sandbox"},
            )
        )
    report = ReadinessEvaluator(session_factory, settings).evaluate()
    critical = next(item for item in report.criteria if item.key == "critical_errors")
    assert not critical.passed
