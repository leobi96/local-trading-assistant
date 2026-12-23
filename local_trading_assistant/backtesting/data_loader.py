from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO, StringIO

import pandas as pd

from local_trading_assistant.core.exceptions import IncompleteMarketDataError
from local_trading_assistant.exchange.base_exchange import BaseExchange

OHLCV = ["timestamp", "open", "high", "low", "close", "volume"]
TIMEFRAME_DURATION = {"15m": pd.Timedelta(minutes=15), "1h": pd.Timedelta(hours=1)}


def normalize_candles(
    frame: pd.DataFrame, symbol: str, timeframe: str, minimum_rows: int = 60
) -> pd.DataFrame:
    missing = set(OHLCV).difference(frame.columns)
    if missing:
        raise IncompleteMarketDataError(
            f"El archivo no contiene: {', '.join(sorted(missing))}"
        )
    result = frame[OHLCV].copy()
    if pd.api.types.is_numeric_dtype(result["timestamp"]):
        unit = "ms" if result["timestamp"].abs().max() > 10_000_000_000 else "s"
        result["timestamp"] = pd.to_datetime(result["timestamp"], unit=unit, utc=True)
    else:
        result["timestamp"] = pd.to_datetime(result["timestamp"], utc=True, errors="coerce")
    for column in OHLCV[1:]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    result = (
        result.dropna()
        .drop_duplicates("timestamp", keep="last")
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    if len(result) < minimum_rows:
        raise IncompleteMarketDataError(
            f"Se necesitan al menos {minimum_rows} velas válidas"
        )
    if (result[["open", "high", "low", "close"]] <= 0).any().any():
        raise IncompleteMarketDataError("El historial contiene precios inválidos")
    result["symbol"] = symbol
    result["timeframe"] = timeframe
    return result


def load_csv(
    content: bytes | str, symbol: str, timeframe: str
) -> pd.DataFrame:
    source = BytesIO(content) if isinstance(content, bytes) else StringIO(content)
    return normalize_candles(pd.read_csv(source), symbol, timeframe)


def resample_to_hourly(candles: pd.DataFrame) -> pd.DataFrame:
    source = candles.copy()
    source["timestamp"] = pd.to_datetime(source["timestamp"], utc=True)
    hourly = (
        source.set_index("timestamp")
        .resample("1h", label="left", closed="left")
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna()
        .reset_index()
    )
    symbol = str(source.iloc[0].get("symbol", "UNKNOWN"))
    return normalize_candles(hourly, symbol, "1h", minimum_rows=1)


class HistoricalDataLoader:
    def __init__(self, exchange: BaseExchange) -> None:
        self.exchange = exchange

    def download(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        batch_limit: int = 1000,
    ) -> pd.DataFrame:
        start_utc = _as_utc(start)
        end_utc = _as_utc(end)
        if start_utc >= end_utc:
            raise ValueError("La fecha inicial debe ser anterior a la final")
        since = int(start_utc.timestamp() * 1000)
        end_ms = int(end_utc.timestamp() * 1000)
        rows: list[list[float]] = []
        while since < end_ms:
            batch = self.exchange.fetch_ohlcv(
                symbol, timeframe, limit=batch_limit, since=since
            )
            if not batch:
                break
            accepted = [row for row in batch if since <= int(row[0]) <= end_ms]
            rows.extend(accepted)
            next_since = int(batch[-1][0]) + 1
            if next_since <= since:
                break
            since = next_since
            if int(batch[-1][0]) >= end_ms or len(batch) < batch_limit:
                break
        if not rows:
            raise IncompleteMarketDataError("No se descargaron velas para esas fechas")
        result = normalize_candles(
            pd.DataFrame(rows, columns=OHLCV), symbol, timeframe
        )
        cutoff = min(pd.Timestamp(end_utc), pd.Timestamp.now(tz="UTC"))
        duration = TIMEFRAME_DURATION.get(timeframe)
        if duration is not None:
            result = result[result["timestamp"] + duration <= cutoff].reset_index(
                drop=True
            )
        if len(result) < 60:
            raise IncompleteMarketDataError(
                "No hay al menos 60 velas cerradas en el periodo solicitado"
            )
        return result


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
