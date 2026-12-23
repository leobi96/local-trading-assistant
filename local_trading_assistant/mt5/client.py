from __future__ import annotations

import importlib
import sys
import time
from datetime import datetime, timezone
from types import ModuleType
from typing import Any

from local_trading_assistant.config.settings import Mt5Settings
from local_trading_assistant.core.exceptions import ConfigurationError, Mt5ConnectionError
from local_trading_assistant.exchange.base_exchange import BaseExchange
from local_trading_assistant.mt5.models import (
    Mt5AccountSnapshot,
    Mt5ConnectionSnapshot,
)


class Mt5ReadOnlyClient(BaseExchange):
    """Adaptador deliberadamente sin métodos de creación o modificación de órdenes."""

    def __init__(
        self, settings: Mt5Settings, module: ModuleType | Any | None = None
    ) -> None:
        self.settings = settings
        self._module = module
        self._connected = False
        self._server_clock_offset_seconds: int | None = None
        self._clock_residual_seconds: float | None = None
        self._clock_synced_at: datetime | None = None
        self._clock_source_symbol: str | None = None

    def connect(self) -> Mt5ConnectionSnapshot:
        if not self.settings.enabled:
            raise ConfigurationError("La conexión MT5 está desactivada.")
        if sys.platform != "win32" and self._module is None:
            raise ConfigurationError("La integración oficial MT5 requiere Windows.")
        mt5 = self._mt5()
        arguments = (
            (self.settings.terminal_path,)
            if self.settings.terminal_path
            else ()
        )
        if not mt5.initialize(*arguments):
            raise Mt5ConnectionError(self._last_error("No se pudo iniciar MT5"))
        self._connected = True
        try:
            terminal = mt5.terminal_info()
            account = mt5.account_info()
            if terminal is None or account is None:
                raise Mt5ConnectionError(
                    self._last_error("MT5 no devolvió información de la cuenta")
                )
            terminal_data = _as_dict(terminal)
            account_data = _as_dict(account)
            if not bool(terminal_data.get("connected", False)):
                raise Mt5ConnectionError("El terminal MT5 no está conectado.")
            demo_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
            if self.settings.require_demo and account_data.get("trade_mode") != demo_mode:
                raise ConfigurationError(
                    "Conexión rechazada: esta fase admite únicamente cuentas MT5 demo."
                )
            return Mt5ConnectionSnapshot(
                connected=True,
                terminal_name=str(terminal_data.get("name", "MetaTrader 5")),
                terminal_path=str(terminal_data.get("path", "")),
                account=Mt5AccountSnapshot(
                    login_masked=_mask_login(account_data.get("login")),
                    server=str(account_data.get("server", "")),
                    currency=str(account_data.get("currency", "")),
                    balance=float(account_data.get("balance", 0)),
                    equity=float(account_data.get("equity", 0)),
                    free_margin=float(account_data.get("margin_free", 0)),
                    leverage=int(account_data.get("leverage", 0)),
                    trade_mode="demo",
                    trade_allowed=bool(account_data.get("trade_allowed", False)),
                    expert_trading_allowed=bool(
                        account_data.get("trade_expert", False)
                    ),
                ),
            )
        except Exception:
            self.close()
            raise

    def fetch_ohlcv(
        self, symbol: str, timeframe: str, limit: int, since: int | None = None
    ) -> list[list[float]]:
        self._require_connection()
        self._ensure_symbol(symbol)
        if since is not None:
            raise ConfigurationError("MT5 read-only todavía no admite el parámetro since.")
        mt5 = self._mt5()
        timeframe_value = {
            "5m": getattr(mt5, "TIMEFRAME_M5"),
            "15m": getattr(mt5, "TIMEFRAME_M15"),
            "1h": getattr(mt5, "TIMEFRAME_H1"),
            "4h": getattr(mt5, "TIMEFRAME_H4"),
            "1d": getattr(mt5, "TIMEFRAME_D1"),
        }.get(timeframe)
        if timeframe_value is None:
            raise ConfigurationError(
                "MT5 solo admite 5m, 15m, 1h, 4h y 1d en esta fase."
            )
        self._synchronize_clock(symbol)
        rates = mt5.copy_rates_from_pos(symbol, timeframe_value, 0, limit)
        if rates is None:
            raise Mt5ConnectionError(self._last_error("MT5 no devolvió velas"))
        return [
            [
                (
                    float(_field(row, "time"))
                    - float(self._server_clock_offset_seconds or 0)
                )
                * 1000,
                float(_field(row, "open")),
                float(_field(row, "high")),
                float(_field(row, "low")),
                float(_field(row, "close")),
                float(_field(row, "tick_volume")),
            ]
            for row in rates
        ]

    def fetch_ticker(self, symbol: str) -> dict:
        self._require_connection()
        self._ensure_symbol(symbol)
        for attempt in range(3):
            tick = self._mt5().symbol_info_tick(symbol)
            if tick is not None:
                data = _as_dict(tick)
                self._update_clock_from_tick(data, symbol)
                bid = float(data.get("bid", 0))
                ask = float(data.get("ask", 0))
                last = float(data.get("last", 0)) or (
                    (bid + ask) / 2 if bid and ask else 0
                )
                if bid > 0 and ask > 0 and last > 0:
                    normalized_tick = (
                        float(data.get("time", 0))
                        - float(self._server_clock_offset_seconds or 0)
                    )
                    return {
                        "bid": bid,
                        "ask": ask,
                        "last": last,
                        "timestamp": normalized_tick * 1000,
                    }
            if attempt < 2:
                time.sleep(0.2)
        raise Mt5ConnectionError(
            "MT5 no devolvió un precio válido después de sincronizar el símbolo."
        )

    def fetch_market_constraints(self, symbol: str) -> dict:
        self._require_connection()
        self._ensure_symbol(symbol)
        info = self._mt5().symbol_info(symbol)
        if info is None:
            raise Mt5ConnectionError(self._last_error("Símbolo MT5 no encontrado"))
        data = _as_dict(info)
        return {
            "minimum_amount": float(data.get("volume_min", 0)),
            "amount_step": float(data.get("volume_step", 0)),
            "maximum_amount": float(data.get("volume_max", 0)),
            "price_precision": int(data.get("digits", 0)),
            "contract_size": float(data.get("trade_contract_size", 0)),
            "point": float(data.get("point", 0)),
            "minimum_stop_points": int(data.get("trade_stops_level", 0)),
            "trade_mode": int(data.get("trade_mode", -1)),
            "path": str(data.get("path", "")),
        }

    def notional_for_one_lot(self, symbol: str, entry_price: float) -> float:
        """Convierte la exposición de un lote a la moneda de la cuenta."""
        self._require_connection()
        self._ensure_symbol(symbol)
        reference_exit = float(entry_price) * 0.5
        value = self._mt5().order_calc_profit(
            self._mt5().ORDER_TYPE_BUY,
            symbol,
            1.0,
            float(entry_price),
            reference_exit,
        )
        if value is None or float(value) == 0:
            raise Mt5ConnectionError(
                "MT5 no pudo convertir la exposición a la moneda de la cuenta."
            )
        return abs(float(value)) * 2

    def close(self) -> None:
        if self._connected:
            self._mt5().shutdown()
            self._connected = False

    def clock_snapshot(self) -> dict:
        offset = self._server_clock_offset_seconds
        return {
            "status": (
                "SYNCHRONIZED" if offset is not None else "UNSYNCHRONIZED"
            ),
            "server_offset_seconds": offset,
            "server_offset_hours": (
                offset / 3600 if offset is not None else None
            ),
            "residual_seconds": self._clock_residual_seconds,
            "synchronized_at_utc": (
                self._clock_synced_at.isoformat()
                if self._clock_synced_at is not None
                else None
            ),
            "source_symbol": self._clock_source_symbol,
        }

    def _mt5(self):
        if self._module is None:
            try:
                self._module = importlib.import_module("MetaTrader5")
            except ImportError as exc:
                raise ConfigurationError(
                    "Instale MetaTrader5 y el terminal MT5 para usar esta conexión."
                ) from exc
        return self._module

    def _require_connection(self) -> None:
        if not self._connected:
            raise Mt5ConnectionError("MT5 no está conectado.")

    def _ensure_symbol(self, symbol: str) -> None:
        info = self._mt5().symbol_info(symbol)
        if info is None:
            raise Mt5ConnectionError(f"El símbolo MT5 {symbol} no existe.")
        data = _as_dict(info)
        if not bool(data.get("visible", False)):
            if not self._mt5().symbol_select(symbol, True):
                raise Mt5ConnectionError(
                    f"MT5 no pudo habilitar {symbol} en Market Watch."
                )

    def _synchronize_clock(self, symbol: str) -> None:
        tick = self._mt5().symbol_info_tick(symbol)
        if tick is None:
            raise Mt5ConnectionError(
                "MT5 no entregó hora de mercado para sincronizar UTC."
            )
        self._update_clock_from_tick(_as_dict(tick), symbol)

    def _update_clock_from_tick(self, data: dict, symbol: str) -> None:
        raw_time = float(data.get("time") or 0)
        if raw_time <= 0:
            raise Mt5ConnectionError(
                "MT5 no entregó un timestamp válido para sincronizar UTC."
            )
        observed_at = datetime.now(timezone.utc)
        if self._server_clock_offset_seconds is not None:
            normalized_tick = raw_time - self._server_clock_offset_seconds
            age_seconds = observed_at.timestamp() - normalized_tick
            if age_seconds > self.settings.maximum_symbol_tick_age_seconds:
                raise Mt5ConnectionError(
                    f"{symbol} no tiene un precio reciente; el tick está "
                    f"atrasado {age_seconds:.0f} segundos o el mercado está "
                    "cerrado. No se usarán sus velas."
                )
            if age_seconds < -self.settings.clock_sync_tolerance_seconds:
                raise Mt5ConnectionError(
                    f"{symbol} entregó un tick con hora futura; no se usarán "
                    "sus velas."
                )
            self._clock_residual_seconds = abs(age_seconds)
            self._clock_synced_at = observed_at
            self._clock_source_symbol = symbol
            return
        offset, residual = detect_server_utc_offset(
            raw_time,
            observed_at=observed_at,
            maximum_offset_hours=(
                self.settings.maximum_server_clock_offset_hours
            ),
            tolerance_seconds=self.settings.clock_sync_tolerance_seconds,
        )
        self._server_clock_offset_seconds = offset
        self._clock_residual_seconds = residual
        self._clock_synced_at = observed_at
        self._clock_source_symbol = symbol

    def _last_error(self, prefix: str) -> str:
        error = self._mt5().last_error()
        return f"{prefix}. Código local: {error!s}"


def _as_dict(value: Any) -> dict:
    if hasattr(value, "_asdict"):
        return dict(value._asdict())
    if isinstance(value, dict):
        return value
    raise Mt5ConnectionError("MT5 devolvió una estructura desconocida.")


def _field(row: Any, name: str) -> Any:
    try:
        return row[name]
    except (KeyError, IndexError, TypeError):
        return getattr(row, name)


def _mask_login(login: Any) -> str:
    text = str(login or "")
    if len(text) <= 4:
        return "*" * len(text)
    return f"{'*' * (len(text) - 4)}{text[-4:]}"


def detect_server_utc_offset(
    raw_tick_seconds: float,
    *,
    observed_at: datetime,
    maximum_offset_hours: float = 14,
    tolerance_seconds: int = 120,
) -> tuple[int, float]:
    """Detecta offsets de servidor en pasos de 30 minutos."""
    observed_at = (
        observed_at.replace(tzinfo=timezone.utc)
        if observed_at.tzinfo is None
        else observed_at.astimezone(timezone.utc)
    )
    delta = raw_tick_seconds - observed_at.timestamp()
    half_hour = 30 * 60
    offset = int(round(delta / half_hour) * half_hour)
    residual = abs(delta - offset)
    if (
        abs(offset) > maximum_offset_hours * 3600
        or residual > tolerance_seconds
    ):
        raise Mt5ConnectionError(
            "La hora del servidor MT5 no pudo validarse contra UTC; "
            "el tick puede estar atrasado o el mercado cerrado. No se "
            "usarán sus velas."
        )
    return offset, residual
