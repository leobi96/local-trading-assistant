from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from local_trading_assistant.core.exceptions import (
    IncompleteMarketDataError,
    StaleMarketDataError,
)


TIMEFRAME_SECONDS = {
    "5m": 5 * 60,
    "15m": 15 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "1d": 24 * 60 * 60,
}


def select_closed_candles(
    frame: pd.DataFrame,
    timeframe: str,
    *,
    now: datetime | None = None,
    maximum_age_seconds: int,
    future_tolerance_seconds: int = 60,
) -> pd.DataFrame:
    """Selecciona barras cerradas usando su apertura UTC y duración real."""
    seconds = TIMEFRAME_SECONDS.get(timeframe)
    if seconds is None:
        raise IncompleteMarketDataError(
            f"Temporalidad no compatible con validación UTC: {timeframe}."
        )
    now = _as_utc(now or datetime.now(timezone.utc))
    timestamps = pd.to_datetime(frame["timestamp"], utc=True)
    future_limit = pd.Timestamp(
        now + timedelta(seconds=future_tolerance_seconds)
    )
    if bool((timestamps > future_limit).any()):
        raise StaleMarketDataError(
            "MT5 entregó una barra con hora futura; no se genera señal."
        )
    closed_limit = pd.Timestamp(now - timedelta(seconds=seconds))
    closed = frame.loc[timestamps <= closed_limit].copy()
    if closed.empty:
        raise IncompleteMarketDataError(
            f"MT5 no entregó velas {timeframe} cerradas."
        )
    closed["timestamp"] = pd.to_datetime(
        closed["timestamp"], utc=True
    )
    closed = closed.reset_index(drop=True)
    latest_close = (
        pd.Timestamp(closed.iloc[-1]["timestamp"]).to_pydatetime()
        + timedelta(seconds=seconds)
    )
    age = (now - _as_utc(latest_close)).total_seconds()
    if age > maximum_age_seconds:
        raise StaleMarketDataError(
            f"Las velas cerradas {timeframe} están atrasadas."
        )
    return closed


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
