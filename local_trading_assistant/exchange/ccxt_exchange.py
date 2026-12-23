from __future__ import annotations

import logging
import math

import ccxt

from local_trading_assistant.core.exceptions import MarketDataError
from local_trading_assistant.exchange.base_exchange import BaseExchange

logger = logging.getLogger(__name__)


class CcxtExchange(BaseExchange):
    """Cliente CCXT público. No carga claves ni expone métodos de órdenes."""

    def __init__(self, exchange_id: str) -> None:
        exchange_class = getattr(ccxt, exchange_id, None)
        if exchange_class is None:
            raise MarketDataError(f"Exchange no compatible: {exchange_id}")
        self._client = exchange_class(
            {
                "enableRateLimit": True,
                "timeout": 15_000,
            }
        )

    def fetch_ohlcv(
        self, symbol: str, timeframe: str, limit: int, since: int | None = None
    ) -> list[list[float]]:
        try:
            if not self._client.has.get("fetchOHLCV"):
                raise MarketDataError("El exchange no ofrece velas OHLCV")
            return self._client.fetch_ohlcv(
                symbol, timeframe=timeframe, since=since, limit=limit
            )
        except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
            logger.warning("No fue posible descargar datos públicos: %s", type(exc).__name__)
            raise MarketDataError(
                "No fue posible descargar datos del exchange. Revise la conexión y el símbolo."
            ) from exc

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()

    def fetch_market_constraints(self, symbol: str) -> dict:
        try:
            self._client.load_markets()
            market = self._client.market(symbol)
            limits = market.get("limits") or {}
            amount_limits = limits.get("amount") or {}
            cost_limits = limits.get("cost") or {}
            precision = market.get("precision") or {}
            return {
                "minimum_amount": amount_limits.get("min"),
                "minimum_cost": cost_limits.get("min"),
                "amount_precision": self._precision_places(precision.get("amount")),
                "price_precision": self._precision_places(precision.get("price")),
            }
        except (ccxt.NetworkError, ccxt.ExchangeError, KeyError) as exc:
            logger.warning(
                "No fue posible consultar restricciones públicas: %s",
                type(exc).__name__,
            )
            raise MarketDataError(
                "No fue posible consultar mínimos y precisión del mercado."
            ) from exc

    def fetch_ticker(self, symbol: str) -> dict:
        try:
            ticker = self._client.fetch_ticker(symbol)
            return {
                "bid": ticker.get("bid"),
                "ask": ticker.get("ask"),
                "last": ticker.get("last"),
            }
        except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
            logger.warning("No fue posible consultar ticker público: %s", type(exc).__name__)
            raise MarketDataError("No fue posible consultar bid y ask del mercado.") from exc

    @staticmethod
    def _precision_places(value) -> int | None:
        if value is None:
            return None
        numeric = float(value)
        if numeric >= 1 and numeric.is_integer():
            return int(numeric)
        if 0 < numeric < 1:
            return max(0, int(round(-math.log10(numeric))))
        return 0
