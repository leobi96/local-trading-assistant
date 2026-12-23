from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from local_trading_assistant.core.exceptions import IncompleteMarketDataError
from local_trading_assistant.exchange.base_exchange import BaseExchange

OHLCV_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


class MarketDataService:
    def __init__(self, exchange: BaseExchange) -> None:
        self.exchange = exchange

    def download_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        rows = self.exchange.fetch_ohlcv(symbol, timeframe, limit)
        if not rows:
            raise IncompleteMarketDataError("El exchange no devolvió velas")
        frame = pd.DataFrame(rows, columns=OHLCV_COLUMNS)
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="ms", utc=True)
        numeric = OHLCV_COLUMNS[1:]
        frame[numeric] = frame[numeric].apply(pd.to_numeric, errors="coerce")
        frame = (
            frame.dropna()
            .drop_duplicates(subset=["timestamp"], keep="last")
            .sort_values("timestamp")
            .reset_index(drop=True)
        )
        if len(frame) < min(limit, 50):
            raise IncompleteMarketDataError("No hay suficientes velas completas")
        if (frame[["open", "high", "low", "close"]] <= 0).any().any():
            raise IncompleteMarketDataError("Se recibieron precios inválidos")
        frame["symbol"] = symbol
        frame["timeframe"] = timeframe
        frame["downloaded_at"] = datetime.now(timezone.utc)
        return frame
