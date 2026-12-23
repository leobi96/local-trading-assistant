from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from local_trading_assistant.config.settings import get_settings


@pytest.fixture
def settings():
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def rising_candles() -> pd.DataFrame:
    count = 180
    end = datetime.now(timezone.utc)
    timestamps = pd.date_range(end=end, periods=count, freq="15min")
    close = np.linspace(100, 140, count) + np.sin(np.arange(count) / 4) * 0.3
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.linspace(100, 200, count),
            "symbol": "BTC/USDT",
            "timeframe": "15m",
            "downloaded_at": end,
        }
    )


@pytest.fixture
def rising_hourly_candles(rising_candles: pd.DataFrame) -> pd.DataFrame:
    frame = rising_candles.copy()
    frame["timestamp"] = pd.date_range(
        end=datetime.now(timezone.utc), periods=len(frame), freq="1h"
    )
    frame["timeframe"] = "1h"
    return frame
