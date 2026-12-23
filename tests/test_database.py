from pathlib import Path

from sqlalchemy import inspect

from local_trading_assistant.storage.database import (
    create_database_engine,
    initialize_database,
)


def test_phase_one_creates_full_planned_schema():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    tables = set(inspect(engine).get_table_names())
    assert {
        "configurations",
        "candles",
        "signals",
        "balances",
        "orders",
        "trades",
        "positions",
        "backtest_results",
        "risk_events",
        "audit_logs",
        "pattern_performance",
        "mt5_managed_positions",
        "mt5_cycle_events",
        "mt5_decisions",
        "mt5_opportunity_funnel",
        "mt5_opportunity_validation_snapshots",
        "mobile_notifications",
    } <= tables


def test_file_sqlite_uses_wal_and_busy_timeout():
    database_path = Path("data/test_sqlite_wal.db")
    related = [
        database_path,
        Path(f"{database_path}-wal"),
        Path(f"{database_path}-shm"),
    ]
    for path in related:
        path.unlink(missing_ok=True)
    engine = create_database_engine("sqlite:///data/test_sqlite_wal.db")
    try:
        with engine.connect() as connection:
            journal_mode = connection.exec_driver_sql(
                "PRAGMA journal_mode"
            ).scalar_one()
            busy_timeout = connection.exec_driver_sql(
                "PRAGMA busy_timeout"
            ).scalar_one()

        assert str(journal_mode).lower() == "wal"
        assert busy_timeout == 30000
    finally:
        engine.dispose()
        for path in related:
            path.unlink(missing_ok=True)
