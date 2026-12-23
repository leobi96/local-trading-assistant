from __future__ import annotations

import importlib
from typing import Any

from local_trading_assistant.config.settings import Mt5Settings
from local_trading_assistant.core.exceptions import ConfigurationError, Mt5ConnectionError
from local_trading_assistant.mt5.client import Mt5ReadOnlyClient
from local_trading_assistant.mt5.execution_models import Mt5OrderRequest


class Mt5DemoBroker:
    """Puente de ejecución que se arma solo después de validar una cuenta demo."""

    def __init__(self, settings: Mt5Settings, module: Any | None = None) -> None:
        self.settings = settings
        self._module = module
        self.reader = Mt5ReadOnlyClient(settings, module)
        self.snapshot = None

    def connect(self):
        if not self.settings.demo_execution_enabled:
            raise ConfigurationError("La ejecución MT5 demo está desactivada.")
        if self.settings.allow_real_trading:
            raise ConfigurationError("La ejecución real MT5 está prohibida.")
        self.snapshot = self.reader.connect()
        return self.snapshot

    def close(self) -> None:
        self.reader.close()

    def ticker(self, symbol: str) -> dict:
        return self.reader.fetch_ticker(symbol)

    def constraints(self, symbol: str) -> dict:
        return self.reader.fetch_market_constraints(symbol)

    def open_positions(self, symbol: str | None = None) -> list[dict]:
        positions = (
            self._mt5().positions_get(symbol=symbol)
            if symbol
            else self._mt5().positions_get()
        )
        if positions is None:
            raise Mt5ConnectionError("MT5 no pudo consultar las posiciones.")
        return [_as_dict(item) for item in positions]

    def loss_for_one_lot(
        self, symbol: str, entry_price: float, stop_loss: float
    ) -> float:
        value = self._mt5().order_calc_profit(
            self._mt5().ORDER_TYPE_BUY,
            symbol,
            1.0,
            entry_price,
            stop_loss,
        )
        if value is None:
            raise Mt5ConnectionError("MT5 no pudo calcular la pérdida del stop.")
        return float(value)

    def margin_for_one_lot(self, symbol: str, entry_price: float) -> float:
        value = self._mt5().order_calc_margin(
            self._mt5().ORDER_TYPE_BUY, symbol, 1.0, entry_price
        )
        if value is None:
            raise Mt5ConnectionError("MT5 no pudo calcular el margen.")
        return float(value)

    def notional_for_one_lot(self, symbol: str, entry_price: float) -> float:
        """Estima la exposición sin apalancar en la moneda de la cuenta."""
        reference_exit = entry_price * 0.5
        value = self._mt5().order_calc_profit(
            self._mt5().ORDER_TYPE_BUY,
            symbol,
            1.0,
            entry_price,
            reference_exit,
        )
        if value is None or float(value) == 0:
            raise Mt5ConnectionError(
                "MT5 no pudo convertir la exposición a la moneda de la cuenta."
            )
        return abs(float(value)) * 2

    def closed_position_result(self, ticket: str) -> dict:
        deals = self._mt5().history_deals_get(position=int(ticket))
        if deals is None:
            raise Mt5ConnectionError(
                "MT5 no pudo consultar el resultado de la posición cerrada."
            )
        rows = [_as_dict(item) for item in deals]
        if not rows:
            return {"realized_profit": None, "exit_price": None}
        realized = sum(
            float(item.get("profit") or 0)
            + float(item.get("commission") or 0)
            + float(item.get("swap") or 0)
            + float(item.get("fee") or 0)
            for item in rows
        )
        exit_rows = [
            item
            for item in rows
            if int(item.get("entry", 0))
            != int(getattr(self._mt5(), "DEAL_ENTRY_IN", 0))
        ]
        exit_price = float((exit_rows or rows)[-1].get("price") or 0) or None
        return {
            "realized_profit": realized,
            "exit_price": exit_price,
        }

    def order_check(self, request: Mt5OrderRequest) -> dict:
        result = self._mt5().order_check(self._native_request(request))
        if result is None:
            raise Mt5ConnectionError("MT5 no devolvió el resultado de order_check.")
        return _as_dict(result)

    def order_send(self, request: Mt5OrderRequest) -> dict:
        result = self._mt5().order_send(self._native_request(request))
        if result is None:
            raise Mt5ConnectionError("MT5 no devolvió resultado después del envío.")
        return _as_dict(result)

    def modify_position_stop(
        self,
        *,
        ticket: str,
        symbol: str,
        stop_loss: float,
        take_profit: float,
    ) -> dict:
        native = {
            "action": self._mt5().TRADE_ACTION_SLTP,
            "position": int(ticket),
            "symbol": symbol,
            "sl": stop_loss,
            "tp": take_profit,
            "magic": self.settings.magic_number,
            "comment": "LTA-protect",
        }
        checked = self._mt5().order_check(native)
        if checked is None:
            raise Mt5ConnectionError(
                "MT5 no confirmó la modificación protectora."
            )
        checked_data = _as_dict(checked)
        if int(checked_data.get("retcode", -1)) != 0:
            return {**checked_data, "stage": "CHECK"}
        result = self._mt5().order_send(native)
        if result is None:
            raise Mt5ConnectionError(
                "Estado dudoso después de modificar el stop."
            )
        return {**_as_dict(result), "stage": "SEND"}

    def close_long_position(
        self,
        *,
        ticket: str,
        symbol: str,
        volume: float,
        bid: float,
    ) -> dict:
        native = {
            "action": self._mt5().TRADE_ACTION_DEAL,
            "position": int(ticket),
            "symbol": symbol,
            "volume": volume,
            "type": self._mt5().ORDER_TYPE_SELL,
            "price": bid,
            "deviation": self.settings.deviation_points,
            "magic": self.settings.magic_number,
            "comment": "LTA-close-long",
            "type_time": self._mt5().ORDER_TIME_GTC,
        }
        checked = self._mt5().order_check(native)
        if checked is None:
            raise Mt5ConnectionError("MT5 no confirmó el cierre de la compra.")
        checked_data = _as_dict(checked)
        if int(checked_data.get("retcode", -1)) != 0:
            return {**checked_data, "stage": "CHECK"}
        result = self._mt5().order_send(native)
        if result is None:
            raise Mt5ConnectionError(
                "Estado dudoso después de solicitar el cierre."
            )
        return {**_as_dict(result), "stage": "SEND"}

    def find_ticket(self, ticket: str) -> dict | None:
        numeric = int(ticket)
        active = self._mt5().orders_get(ticket=numeric)
        if active:
            return _as_dict(active[0])
        history = self._mt5().history_orders_get(ticket=numeric)
        if history:
            return _as_dict(history[0])
        return None

    def _native_request(self, request: Mt5OrderRequest) -> dict:
        return {
            "action": self._mt5().TRADE_ACTION_DEAL,
            "symbol": request.symbol,
            "volume": request.volume,
            "type": self._mt5().ORDER_TYPE_BUY,
            "price": request.price,
            "sl": request.stop_loss,
            "tp": request.take_profit,
            "deviation": self.settings.deviation_points,
            "magic": self.settings.magic_number,
            "comment": f"LTA-{request.client_order_id[-20:]}",
            "type_time": self._mt5().ORDER_TIME_GTC,
        }

    def _mt5(self):
        if self._module is None:
            self._module = importlib.import_module("MetaTrader5")
        return self._module


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if hasattr(value, "_asdict"):
        return dict(value._asdict())
    raise Mt5ConnectionError("MT5 devolvió una respuesta desconocida.")
