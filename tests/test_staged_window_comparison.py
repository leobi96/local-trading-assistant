from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.staged_window_comparison import (
    Mt5StagedWindowComparisonService,
)
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5StagedLongSetupRepository,
)


@pytest.fixture
def comparison_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_fourth_m15_window_is_measured_without_changing_execution(
    settings, comparison_factory
):
    confirmation = datetime(2026, 7, 30, 12, 0, tzinfo=timezone.utc)
    Mt5StagedLongSetupRepository(comparison_factory).arm_if_missing(
        {
            "setup_key": "EURUSD|15m|test",
            "symbol": "EURUSD",
            "confirmation_timestamp": confirmation,
            "status": "ARMED",
            "armed_at": confirmation + timedelta(minutes=15),
            "expires_at": confirmation + timedelta(minutes=75),
            "context": {},
            "created_at": confirmation,
            "updated_at": confirmation,
        }
    )
    report = SimpleNamespace(
        timeframe_candles={"EURUSD": {"5m": _m5_frame(confirmation)}}
    )

    result = Mt5StagedWindowComparisonService(
        comparison_factory, settings
    ).process(report, now=confirmation + timedelta(minutes=80))

    assert result["resolved_this_cycle"] == 1
    assert result["baseline_triggered"] == 0
    assert result["comparison_triggered"] == 1
    assert result["extra_triggers"] == 1
    assert result["execution_window_unchanged"] is True


def _m5_frame(confirmation: datetime) -> pd.DataFrame:
    timestamps = [
        confirmation - timedelta(minutes=15) + timedelta(minutes=5 * index)
        for index in range(19)
    ]
    close = [100.0] * len(timestamps)
    open_ = [99.9] * len(timestamps)
    high = [100.2] * len(timestamps)
    low = [99.7] * len(timestamps)
    trigger_index = timestamps.index(
        confirmation + timedelta(minutes=60)
    )
    close[trigger_index] = 101.0
    open_[trigger_index] = 100.1
    high[trigger_index] = 101.2
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": [100] * len(timestamps),
        }
    )
