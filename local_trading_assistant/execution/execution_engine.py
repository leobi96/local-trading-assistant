from __future__ import annotations

import uuid
from collections.abc import Callable
from decimal import Decimal, ROUND_DOWN

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import SandboxSettings
from local_trading_assistant.core.enums import OrderStatus
from local_trading_assistant.core.exceptions import (
    ConfigurationError,
    ExecutionHaltedError,
    SandboxExchangeError,
    SandboxNetworkError,
    SandboxRejectedError,
)
from local_trading_assistant.execution.models import (
    ExecutionResult,
    SandboxOrderRequest,
)
from local_trading_assistant.storage.models import (
    ExecutionStateRecord,
    OrderRecord,
    RiskEventRecord,
)

SANDBOX_RESUME_CONFIRMATION = "REANUDAR SANDBOX"
SANDBOX_ORDER_CONFIRMATION = "CONFIRMAR ORDEN SANDBOX"

ACTIVE_STATUSES = {
    OrderStatus.PENDING_SUBMIT.value,
    OrderStatus.OPEN.value,
    OrderStatus.PARTIALLY_FILLED.value,
    OrderStatus.UNKNOWN.value,
}


class SandboxExecutionEngine:
    """Ejecución testnet persistente con bloqueo ante estados dudosos."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        exchange,
        settings: SandboxSettings,
    ) -> None:
        self.session_factory = session_factory
        self.exchange = exchange
        self.settings = settings
        with self.session_factory.begin() as session:
            if session.get(ExecutionStateRecord, "sandbox") is None:
                session.add(
                    ExecutionStateRecord(
                        environment="sandbox", halted=False, reason=""
                    )
                )

    def state(self) -> dict:
        with self.session_factory() as session:
            state = session.get(ExecutionStateRecord, "sandbox")
            return {"halted": state.halted, "reason": state.reason}

    def fetch_balance(self) -> dict:
        self._require_enabled()
        raw = self._safe_query(self.exchange.fetch_balance)
        return {
            "free": raw.get("free") or {},
            "used": raw.get("used") or {},
            "total": raw.get("total") or {},
        }

    def submit_order(self, request: SandboxOrderRequest) -> ExecutionResult:
        self._require_enabled()
        client_order_id = request.client_order_id or f"sandbox-{uuid.uuid4()}"
        existing = self._find_order(client_order_id)
        if existing is not None:
            return self._result_from_record(existing, "Orden duplicada: no se reenvió.")
        self._require_running()
        if request.amount * request.price > self.settings.maximum_test_order_quote:
            raise ConfigurationError(
                "La orden supera el valor máximo configurado para pruebas sandbox."
            )
        constraints = self._safe_query(
            self.exchange.fetch_market_constraints, request.symbol
        )
        self._validate_market_constraints(request, constraints)
        balance = self.fetch_balance()
        self._validate_balance(request, balance)

        with self.session_factory.begin() as session:
            session.add(
                OrderRecord(
                    client_order_id=client_order_id,
                    status=OrderStatus.PENDING_SUBMIT.value,
                    payload={
                        "environment": "sandbox",
                        "symbol": request.symbol,
                        "side": request.side,
                        "type": "limit",
                        "amount": request.amount,
                        "price": request.price,
                        "exchange_order_id": None,
                        "filled": 0,
                        "remaining": request.amount,
                    },
                )
            )

        try:
            response = self.exchange.create_limit_order(
                request.symbol,
                request.side,
                request.amount,
                request.price,
                client_order_id,
            )
        except SandboxRejectedError as exc:
            return self._update_from_error(
                client_order_id, OrderStatus.REJECTED, str(exc)
            )
        except (SandboxNetworkError, SandboxExchangeError) as exc:
            result = self._update_from_error(
                client_order_id, OrderStatus.UNKNOWN, str(exc)
            )
            self.halt(
                "Estado de orden desconocido después del envío; no enviar otra orden."
            )
            return result
        except Exception:
            result = self._update_from_error(
                client_order_id,
                OrderStatus.UNKNOWN,
                "Error inesperado después del envío.",
            )
            self.halt(
                "Estado de orden desconocido después del envío; no enviar otra orden."
            )
            return result

        normalized = self._normalize_exchange_order(response, request.amount)
        if normalized["exchange_order_id"] is None:
            result = self._update_from_error(
                client_order_id,
                OrderStatus.UNKNOWN,
                "El exchange no devolvió identificador de orden.",
            )
            self.halt("Orden sin identificador remoto; reconciliación obligatoria.")
            return result
        return self._update_order(client_order_id, normalized)

    def confirm_order(self, client_order_id: str) -> ExecutionResult:
        self._require_enabled()
        record = self._find_order(client_order_id)
        if record is None:
            raise ConfigurationError("La orden local no existe.")
        exchange_order_id = record.payload.get("exchange_order_id")
        symbol = record.payload.get("symbol")
        if not exchange_order_id:
            self._mark_unknown_and_halt(
                client_order_id, "No existe identificador remoto para consultar."
            )
            return self._result_from_record(
                self._find_order(client_order_id),
                "Estado desconocido; sistema detenido.",
            )
        try:
            response = self._safe_query(
                self.exchange.fetch_order, exchange_order_id, symbol
            )
        except (SandboxNetworkError, SandboxExchangeError) as exc:
            self._mark_unknown_and_halt(client_order_id, str(exc))
            return self._result_from_record(
                self._find_order(client_order_id), str(exc)
            )
        normalized = self._normalize_exchange_order(
            response, float(record.payload.get("amount") or 0)
        )
        return self._update_order(client_order_id, normalized)

    def cancel_order(self, client_order_id: str) -> ExecutionResult:
        self._require_enabled()
        self._require_running()
        record = self._find_order(client_order_id)
        if record is None:
            raise ConfigurationError("La orden local no existe.")
        exchange_order_id = record.payload.get("exchange_order_id")
        if not exchange_order_id:
            self._mark_unknown_and_halt(
                client_order_id, "No se puede cancelar sin identificador remoto."
            )
            return self._result_from_record(self._find_order(client_order_id))
        try:
            response = self.exchange.cancel_order(
                exchange_order_id, record.payload.get("symbol")
            )
        except SandboxRejectedError as exc:
            return self.confirm_order(client_order_id)
        except (SandboxNetworkError, SandboxExchangeError) as exc:
            self._mark_unknown_and_halt(client_order_id, str(exc))
            return self._result_from_record(self._find_order(client_order_id))
        normalized = self._normalize_exchange_order(
            response, float(record.payload.get("amount") or 0)
        )
        if normalized["status"] == OrderStatus.UNKNOWN.value:
            normalized["status"] = OrderStatus.CANCELLED.value
        return self._update_order(client_order_id, normalized)

    def reconcile(self, symbol: str | None = None) -> dict:
        self._require_enabled()
        try:
            remote_open = self._safe_query(self.exchange.fetch_open_orders, symbol)
        except (SandboxNetworkError, SandboxExchangeError) as exc:
            self.halt(f"No fue posible reconciliar órdenes: {exc}")
            return {"consistent": False, "reason": str(exc), "checked": 0}

        local_active = self._active_records()
        local_by_exchange_id = {
            str(item.payload.get("exchange_order_id")): item
            for item in local_active
            if item.payload.get("exchange_order_id")
        }
        remote_by_id = {
            str(item.get("id")): item for item in remote_open if item.get("id")
        }
        orphan_remote = set(remote_by_id).difference(local_by_exchange_id)
        if orphan_remote:
            reason = "Existen órdenes abiertas en sandbox sin registro local."
            self.halt(reason)
            return {
                "consistent": False,
                "reason": reason,
                "checked": len(local_active),
            }

        for exchange_id, record in local_by_exchange_id.items():
            if exchange_id in remote_by_id:
                normalized = self._normalize_exchange_order(
                    remote_by_id[exchange_id],
                    float(record.payload.get("amount") or 0),
                )
                self._update_order(record.client_order_id, normalized)
            else:
                result = self.confirm_order(record.client_order_id)
                if result.status == OrderStatus.UNKNOWN.value:
                    return {
                        "consistent": False,
                        "reason": "Una orden local conserva estado desconocido.",
                        "checked": len(local_active),
                    }

        pending_without_id = [
            item for item in local_active if not item.payload.get("exchange_order_id")
        ]
        if pending_without_id:
            reason = "Hay órdenes locales pendientes sin identificador remoto."
            self.halt(reason)
            return {
                "consistent": False,
                "reason": reason,
                "checked": len(local_active),
            }
        return {"consistent": True, "reason": "", "checked": len(local_active)}

    def halt(self, reason: str) -> None:
        with self.session_factory.begin() as session:
            state = session.get(ExecutionStateRecord, "sandbox")
            state.halted = True
            state.reason = reason
            session.add(
                RiskEventRecord(
                    event_type="SANDBOX_HALT",
                    severity="CRITICAL",
                    message=reason,
                )
            )

    def resume(self, confirmation: str) -> bool:
        if confirmation != SANDBOX_RESUME_CONFIRMATION:
            return False
        if any(
            item.status == OrderStatus.UNKNOWN.value for item in self._active_records()
        ):
            return False
        with self.session_factory.begin() as session:
            state = session.get(ExecutionStateRecord, "sandbox")
            state.halted = False
            state.reason = ""
        return True

    def emergency_stop(self) -> dict:
        """Bloquea primero y luego intenta cancelar órdenes conocidas."""
        self._require_enabled()
        self.halt("Parada de emergencia asistida.")
        cancelled: list[str] = []
        uncertain: list[str] = []
        for record in self._active_records():
            exchange_order_id = record.payload.get("exchange_order_id")
            if not exchange_order_id:
                self._update_from_error(
                    record.client_order_id,
                    OrderStatus.UNKNOWN,
                    "Emergencia: orden sin identificador remoto.",
                )
                uncertain.append(record.client_order_id)
                continue
            try:
                response = self.exchange.cancel_order(
                    exchange_order_id, record.payload.get("symbol")
                )
                normalized = self._normalize_exchange_order(
                    response, float(record.payload.get("amount") or 0)
                )
                if normalized["status"] == OrderStatus.UNKNOWN.value:
                    normalized["status"] = OrderStatus.CANCELLED.value
                self._update_order(record.client_order_id, normalized)
                cancelled.append(record.client_order_id)
            except SandboxRejectedError:
                result = self.confirm_order(record.client_order_id)
                if result.status not in {
                    OrderStatus.FILLED.value,
                    OrderStatus.CANCELLED.value,
                    OrderStatus.REJECTED.value,
                }:
                    uncertain.append(record.client_order_id)
            except (SandboxNetworkError, SandboxExchangeError) as exc:
                self._update_from_error(
                    record.client_order_id, OrderStatus.UNKNOWN, str(exc)
                )
                uncertain.append(record.client_order_id)
        return {
            "halted": True,
            "cancelled": cancelled,
            "uncertain": uncertain,
        }

    def list_orders(self, limit: int = 100) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(OrderRecord).order_by(OrderRecord.created_at.desc()).limit(limit)
            ).all()
        return [
            {
                "client_order_id": item.client_order_id,
                "status": item.status,
                "created_at": item.created_at,
                **item.payload,
            }
            for item in records
            if item.payload.get("environment") == "sandbox"
        ]

    def _safe_query(self, function: Callable, *args):
        last_error = None
        for _ in range(self.settings.safe_query_retries):
            try:
                return function(*args)
            except SandboxNetworkError as exc:
                last_error = exc
        if last_error:
            raise last_error
        raise SandboxExchangeError("Consulta sandbox sin respuesta.")

    def _normalize_exchange_order(self, response: dict, requested_amount: float) -> dict:
        amount = float(response.get("amount") or requested_amount or 0)
        filled = float(response.get("filled") or 0)
        remaining_value = response.get("remaining")
        remaining = (
            float(remaining_value)
            if remaining_value is not None
            else max(0, amount - filled)
        )
        raw_status = str(response.get("status") or "").lower()
        if filled > 0 and remaining > 0:
            status = OrderStatus.PARTIALLY_FILLED
        elif raw_status in {"closed", "filled"} or (amount > 0 and filled >= amount):
            status = OrderStatus.FILLED
        elif raw_status in {"canceled", "cancelled"}:
            status = OrderStatus.CANCELLED
        elif raw_status in {"rejected", "expired"}:
            status = OrderStatus.REJECTED
        elif raw_status in {"open", "new"}:
            status = OrderStatus.OPEN
        else:
            status = OrderStatus.UNKNOWN
        return {
            "status": status.value,
            "exchange_order_id": (
                str(response.get("id")) if response.get("id") is not None else None
            ),
            "filled": filled,
            "remaining": remaining,
            "average": response.get("average"),
            "cost": response.get("cost"),
        }

    def _update_order(self, client_order_id: str, values: dict) -> ExecutionResult:
        with self.session_factory.begin() as session:
            record = session.scalar(
                select(OrderRecord).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )
            payload = dict(record.payload)
            payload.update(
                {
                    "exchange_order_id": values.get("exchange_order_id")
                    or payload.get("exchange_order_id"),
                    "filled": values.get("filled", payload.get("filled", 0)),
                    "remaining": values.get(
                        "remaining", payload.get("remaining", 0)
                    ),
                    "average": values.get("average"),
                    "cost": values.get("cost"),
                }
            )
            record.payload = payload
            record.status = values["status"]
        return self._result_from_record(self._find_order(client_order_id))

    def _update_from_error(
        self, client_order_id: str, status: OrderStatus, message: str
    ) -> ExecutionResult:
        with self.session_factory.begin() as session:
            record = session.scalar(
                select(OrderRecord).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )
            payload = dict(record.payload)
            payload["message"] = message
            record.payload = payload
            record.status = status.value
        return self._result_from_record(self._find_order(client_order_id), message)

    def _mark_unknown_and_halt(self, client_order_id: str, reason: str) -> None:
        self._update_from_error(client_order_id, OrderStatus.UNKNOWN, reason)
        self.halt(reason)

    def _find_order(self, client_order_id: str) -> OrderRecord | None:
        with self.session_factory() as session:
            return session.scalar(
                select(OrderRecord).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )

    def _active_records(self) -> list[OrderRecord]:
        with self.session_factory() as session:
            records = session.scalars(
                select(OrderRecord).where(OrderRecord.status.in_(ACTIVE_STATUSES))
            ).all()
        return [
            item
            for item in records
            if item.payload.get("environment") == "sandbox"
        ]

    def _result_from_record(
        self, record: OrderRecord, message: str = ""
    ) -> ExecutionResult:
        return ExecutionResult(
            client_order_id=record.client_order_id,
            status=record.status,
            exchange_order_id=record.payload.get("exchange_order_id"),
            filled=float(record.payload.get("filled") or 0),
            remaining=float(record.payload.get("remaining") or 0),
            message=message or record.payload.get("message", ""),
        )

    def _require_enabled(self) -> None:
        if not self.settings.enabled:
            raise ConfigurationError(
                "Sandbox está desactivado. Cambie sandbox.enabled a true."
            )
        if self.settings.allow_withdrawals:
            raise ConfigurationError("Los permisos de retiro están prohibidos.")

    def _require_running(self) -> None:
        state = self.state()
        if state["halted"]:
            raise ExecutionHaltedError(
                f"Ejecución sandbox detenida: {state['reason']}"
            )

    def _validate_balance(self, request: SandboxOrderRequest, balance: dict) -> None:
        base, quote = request.symbol.split("/", maxsplit=1)
        free = balance.get("free") or {}
        if request.side == "BUY":
            required = request.amount * request.price
            if float(free.get(quote) or 0) < required:
                raise ConfigurationError(
                    "Saldo sandbox disponible insuficiente para la compra."
                )
        elif float(free.get(base) or 0) < request.amount:
            raise ConfigurationError(
                "Saldo sandbox disponible insuficiente; no se permiten ventas en corto."
            )

    def _validate_market_constraints(
        self, request: SandboxOrderRequest, constraints: dict
    ) -> None:
        minimum_amount = constraints.get("minimum_amount")
        minimum_cost = constraints.get("minimum_cost")
        if minimum_amount is not None and request.amount < float(minimum_amount):
            raise ConfigurationError("Cantidad inferior al mínimo del sandbox.")
        if (
            minimum_cost is not None
            and request.amount * request.price < float(minimum_cost)
        ):
            raise ConfigurationError("Valor inferior al mínimo del sandbox.")
        for value, key, label in (
            (request.amount, "amount_precision", "cantidad"),
            (request.price, "price_precision", "precio"),
        ):
            precision = constraints.get(key)
            if precision is None:
                continue
            quantum = Decimal("1").scaleb(-int(precision))
            normalized = Decimal(str(value)).quantize(quantum, rounding=ROUND_DOWN)
            if normalized != Decimal(str(value)):
                raise ConfigurationError(
                    f"La {label} excede la precisión permitida por el sandbox."
                )
