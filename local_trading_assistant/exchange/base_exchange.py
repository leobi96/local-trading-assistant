from __future__ import annotations

from abc import ABC, abstractmethod


class BaseExchange(ABC):
    @abstractmethod
    def fetch_ohlcv(
        self, symbol: str, timeframe: str, limit: int, since: int | None = None
    ) -> list[list[float]]:
        """Devuelve velas OHLCV públicas."""

    @abstractmethod
    def close(self) -> None:
        """Libera recursos de red."""

    @abstractmethod
    def fetch_market_constraints(self, symbol: str) -> dict:
        """Obtiene mínimos y precisión públicos del mercado."""

    @abstractmethod
    def fetch_ticker(self, symbol: str) -> dict:
        """Obtiene bid, ask y último precio públicos."""
