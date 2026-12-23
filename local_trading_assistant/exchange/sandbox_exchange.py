from __future__ import annotations

import logging

import ccxt

from local_trading_assistant.core.exceptions import (
    ConfigurationError,
    SandboxExchangeError,
    SandboxNetworkError,
    SandboxRejectedError,
)
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import ExchangeCredentials
from local_trading_assistant.exchange.ccxt_exchange import CcxtExchange

logger = logging.getLogger(__name__)


class CcxtSandboxExchange:
    """Cliente privado que activa sandbox antes de cualquier otra llamada."""

    def __init__(
        self, exchange_id: str, credentials: ExchangeCredentials
    ) -> None:
        exchange_class = getattr(ccxt, exchange_id, None)
        if exchange_class is None:
            raise ConfigurationError(f"Exchange no compatible: {exchange_id}")
        options = {
            "apiKey": credentials.api_key,
            "secret": credentials.secret,
            "enableRateLimit": True,
            "timeout": 15_000,
        }
        if credentials.password:
            options["password"] = credentials.password
        self._client = exchange_class(options)
        # Regla de seguridad: esta debe ser la primera llamada al cliente.
        try:
            self._client.set_sandbox_mode(True)
        except Exception as exc:
            raise ConfigurationError(
                "El exchange no pudo activar sandbox; no se realizó ninguna llamada privada."
            ) from exc

    def fetch_balance(self) -> dict:
        return self._call("balance", self._client.fetch_balance)

    def fetch_ohlcv(
        self, symbol: str, timeframe: str, limit: int, since: int | None = None
    ) -> list[list[float]]:
        return self._call(
            "fetch_ohlcv",
            self._client.fetch_ohlcv,
            symbol,
            timeframe,
            since,
            limit,
        )

    def fetch_ticker(self, symbol: str) -> dict:
        ticker = self._call("fetch_ticker", self._client.fetch_ticker, symbol)
        return {
            "bid": ticker.get("bid"),
            "ask": ticker.get("ask"),
            "last": ticker.get("last"),
        }

    def fetch_market_constraints(self, symbol: str) -> dict:
        self._call("load_markets", self._client.load_markets)
        market = self._client.market(symbol)
        limits = market.get("limits") or {}
        precision = market.get("precision") or {}
        return {
            "minimum_amount": (limits.get("amount") or {}).get("min"),
            "minimum_cost": (limits.get("cost") or {}).get("min"),
            "amount_precision": CcxtExchange._precision_places(
                precision.get("amount")
            ),
            "price_precision": CcxtExchange._precision_places(
                precision.get("price")
            ),
        }

    def create_limit_order(
        self,
        symbol: str,
        side: str,
        amount: float,
        price: float,
        client_order_id: str,
    ) -> dict:
        return self._call(
            "create_order",
            self._client.create_order,
            symbol,
            "limit",
            side.lower(),
            amount,
            price,
            {"clientOrderId": client_order_id},
        )

    def fetch_order(self, exchange_order_id: str, symbol: str) -> dict:
        return self._call(
            "fetch_order", self._client.fetch_order, exchange_order_id, symbol
        )

    def fetch_open_orders(self, symbol: str | None = None) -> list[dict]:
        return self._call("fetch_open_orders", self._client.fetch_open_orders, symbol)

    def cancel_order(self, exchange_order_id: str, symbol: str) -> dict:
        return self._call(
            "cancel_order", self._client.cancel_order, exchange_order_id, symbol
        )

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()

    def _call(self, operation: str, function, *args):
        try:
            return function(*args)
        except ccxt.NetworkError as exc:
            logger.warning("Fallo de red sandbox durante %s", operation)
            raise SandboxNetworkError(
                "Fallo de red en sandbox; el estado debe verificarse antes de continuar."
            ) from exc
        except (ccxt.InvalidOrder, ccxt.InsufficientFunds) as exc:
            logger.info("Orden sandbox rechazada durante %s", operation)
            raise SandboxRejectedError(
                f"Orden sandbox rechazada: {redact_secrets(type(exc).__name__)}"
            ) from exc
        except ccxt.ExchangeError as exc:
            logger.warning("Error sandbox del exchange durante %s", operation)
            raise SandboxExchangeError(
                f"Error del exchange sandbox: {redact_secrets(type(exc).__name__)}"
            ) from exc
