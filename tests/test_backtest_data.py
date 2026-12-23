from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from local_trading_assistant.backtesting.data_loader import (
    HistoricalDataLoader,
    load_csv,
    resample_to_hourly,
)
from local_trading_assistant.core.exceptions import IncompleteMarketDataError


def test_csv_is_normalized_and_sorted(rising_candles):
    content = rising_candles[
        ["timestamp", "open", "high", "low", "close", "volume"]
    ].sort_values("timestamp", ascending=False).to_csv(index=False)
    result = load_csv(content, "BTC/USDT", "15m")
    assert result["timestamp"].is_monotonic_increasing
    assert str(result["timestamp"].dt.tz) == "UTC"


def test_csv_missing_column_is_rejected(rising_candles):
    content = rising_candles.drop(columns=["volume"]).to_csv(index=False)
    with pytest.raises(IncompleteMarketDataError):
        load_csv(content, "BTC/USDT", "15m")


def test_hourly_resampling_uses_ohlcv_aggregation(rising_candles):
    hourly = resample_to_hourly(rising_candles)
    first_hour = hourly.iloc[0]["timestamp"]
    source = rising_candles.copy()
    source["hour"] = source["timestamp"].dt.floor("1h")
    first_source = source[source["hour"] == first_hour]
    assert hourly.iloc[0]["open"] == first_source.iloc[0]["open"]
    assert hourly.iloc[0]["close"] == first_source.iloc[-1]["close"]
    assert hourly.iloc[0]["volume"] == pytest.approx(first_source["volume"].sum())


class PaginatedExchange:
    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def fetch_ohlcv(self, symbol, timeframe, limit, since=None):
        self.calls += 1
        eligible = [row for row in self.rows if row[0] >= since]
        return eligible[:limit]

    def close(self):
        pass


def test_historical_download_paginates_without_duplicates():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        [
            int((start + timedelta(minutes=15 * index)).timestamp() * 1000),
            100,
            101,
            99,
            100,
            10,
        ]
        for index in range(80)
    ]
    exchange = PaginatedExchange(rows)
    result = HistoricalDataLoader(exchange).download(
        "BTC/USDT", "15m", start, start + timedelta(minutes=15 * 80), batch_limit=25
    )
    assert len(result) == 80
    assert result["timestamp"].is_unique
    assert exchange.calls == 4
