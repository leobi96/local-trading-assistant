from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from local_trading_assistant.core.exceptions import StaleMarketDataError
from local_trading_assistant.market_data.time_integrity import (
    select_closed_candles,
)


def _frame(timestamps) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100.5,
            "volume": 1000,
            "symbol": "EURUSD",
            "timeframe": "15m",
        }
    )


def test_only_completed_bars_are_selected():
    now = datetime(2026, 7, 29, 12, 7, tzinfo=timezone.utc)
    frame = _frame(
        pd.date_range(
            "2026-07-29 10:45",
            "2026-07-29 12:00",
            freq="15min",
            tz="UTC",
        )
    )
    closed = select_closed_candles(
        frame,
        "15m",
        now=now,
        maximum_age_seconds=1800,
    )
    assert closed.iloc[-1]["timestamp"] == pd.Timestamp(
        "2026-07-29 11:45", tz="UTC"
    )
    assert pd.Timestamp("2026-07-29 12:00", tz="UTC") not in set(
        closed["timestamp"]
    )


def test_future_bar_blocks_the_entire_frame():
    now = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    frame = _frame(
        [
            now - timedelta(minutes=15),
            now + timedelta(minutes=5),
        ]
    )
    with pytest.raises(StaleMarketDataError, match="hora futura"):
        select_closed_candles(
            frame,
            "15m",
            now=now,
            maximum_age_seconds=1800,
            future_tolerance_seconds=60,
        )


def test_stale_closed_bar_is_rejected():
    now = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    frame = _frame([now - timedelta(hours=2)])
    with pytest.raises(StaleMarketDataError, match="atrasadas"):
        select_closed_candles(
            frame,
            "15m",
            now=now,
            maximum_age_seconds=1800,
        )
