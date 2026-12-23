from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import Mt5Settings
from local_trading_assistant.core.enums import OrderStatus
from local_trading_assistant.core.exceptions import ConfigurationError, ExecutionHaltedError
from local_trading_assistant.mt5.execution_models import (
    Mt5ExecutionResult,
    Mt5OrderRequest,
)
from local_trading_assistant.storage.models import (
    ExecutionStateRecord,
    OrderRecord,
    RiskEventRecord,
)

MT5_DEMO_RESUME_CONFIRMATION = "REANUDAR MT5 DEMO"


class Mt5DemoExecutionEngine:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        broker,
        settings: Mt5Settings,
    ) -> None:
        self.session_factory = session_factory
        self.broker = broker
        self.settings = settings
        with self.session_factory.begin() as session:
            if session.get(ExecutionStateRecord, "mt5_demo") is None:
                session.add(
                    ExecutionStateRecord(
                        environment="mt5_demo", halted=False, reason=""
                    )
                )

    def state(self) -> dict:
        with self.session_factory() as session:
            state = session.get(ExecutionStateRecord, "mt5_demo")
            return {"halted": state.halted, "reason": state.reason}

    def submit(self, request: Mt5OrderRequest) -> Mt5ExecutionResult:
        self._require_enabled()
        existing = self._find(request.client_order_id)
        if existing:
            return self._result(existing, "Orden duplicada: no se reenvió.")
        if self.state()["halted"]:
            raise ExecutionHaltedError("La ejecución MT5 demo está detenida.")
        checked = self.broker.order_check(request)
        if int(checked.get("retcode", -1)) != 0:
            return Mt5ExecutionResult(
                client_order_id=request.client_order_id,
                status=OrderStatus.REJECTED.value,
                message=str(checked.get("comment") or "order_check rechazó la orden."),
            )
        with self.session_factory.begin() as session:
            session.add(
                OrderRecord(
                    client_order_id=request.client_order_id,
                    status=OrderStatus.PENDING_SUBMIT.value,
                    payload={
                        "environment": "mt5_demo",
                        "symbol": request.symbol,
                        "side": "BUY",
                        "type": "market",
                        "amount": request.volume,
                        "price": request.price,
                        "stop_loss": request.stop_loss,
                        "take_profit": request.take_profit,
                        "ticket": None,
                    },
                )
            )
        try:
            response = self.broker.order_send(request)
        except Exception:
            self._set_unknown_and_halt(
                request.client_order_id,
                "Duda después de order_send; no se enviará otra orden.",
            )
            return self._result(self._find(request.client_order_id))
        status = _retcode_status(response, self.broker)
        ticket = response.get("order") or response.get("deal")
        if status in {
            OrderStatus.OPEN.value,
            OrderStatus.PARTIALLY_FILLED.value,
            OrderStatus.FILLED.value,
        } and not ticket:
            status = OrderStatus.UNKNOWN.value
        with self.session_factory.begin() as session:
            record = session.get(OrderRecord, self._find(request.client_order_id).id)
            payload = dict(record.payload)
            payload["ticket"] = str(ticket) if ticket else None
            payload["filled"] = float(response.get("volume") or 0)
            payload["executed_price"] = float(response.get("price") or 0)
            payload["comment"] = str(response.get("comment") or "")
            record.payload = payload
            record.status = status
        if status == OrderStatus.UNKNOWN.value:
            self.halt("Orden MT5 con estado desconocido; reconciliación obligatoria.")
        return self._result(self._find(request.client_order_id))

    def reconcile(self, client_order_id: str) -> Mt5ExecutionResult:
        record = self._find(client_order_id)
        if record is None:
            raise ConfigurationError("La orden MT5 local no existe.")
        ticket = record.payload.get("ticket")
        if not ticket:
            self._set_unknown_and_halt(
                client_order_id, "No existe ticket MT5 para reconciliar."
            )
            return self._result(self._find(client_order_id))
        remote = self.broker.find_ticket(ticket)
        if remote is None:
            self._set_unknown_and_halt(
                client_order_id, "MT5 no encontró el ticket; estado dudoso."
            )
            return self._result(self._find(client_order_id))
        status = _remote_state_status(remote, self.broker)
        with self.session_factory.begin() as session:
            stored = session.get(OrderRecord, record.id)
            stored.status = status
        return self._result(self._find(client_order_id))

    def emergency_stop(self) -> None:
        self.halt(
            "Parada de emergencia MT5: nuevas órdenes bloqueadas. "
            "Revise posiciones abiertas manualmente en MT5."
        )

    def resume(self, phrase: str) -> bool:
        if phrase != MT5_DEMO_RESUME_CONFIRMATION:
            return False
        with self.session_factory() as session:
            unknown = session.scalar(
                select(OrderRecord).where(
                    OrderRecord.status == OrderStatus.UNKNOWN.value,
                    OrderRecord.payload["environment"].as_string() == "mt5_demo",
                )
            )
        if unknown is not None:
            return False
        with self.session_factory.begin() as session:
            state = session.get(ExecutionStateRecord, "mt5_demo")
            state.halted = False
            state.reason = ""
        return True

    def halt(self, reason: str) -> None:
        with self.session_factory.begin() as session:
            state = session.get(ExecutionStateRecord, "mt5_demo")
            state.halted = True
            state.reason = reason
            session.add(
                RiskEventRecord(
                    event_type="MT5_DEMO_HALT",
                    severity="CRITICAL",
                    message=reason,
                )
            )

    def _set_unknown_and_halt(self, client_order_id: str, reason: str) -> None:
        record = self._find(client_order_id)
        with self.session_factory.begin() as session:
            stored = session.get(OrderRecord, record.id)
            stored.status = OrderStatus.UNKNOWN.value
            payload = dict(stored.payload)
            payload["comment"] = reason
            stored.payload = payload
        self.halt(reason)

    def _find(self, client_order_id: str):
        with self.session_factory() as session:
            return session.scalar(
                select(OrderRecord).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )

    def _result(self, record: OrderRecord, message: str = "") -> Mt5ExecutionResult:
        return Mt5ExecutionResult(
            client_order_id=record.client_order_id,
            status=record.status,
            ticket=record.payload.get("ticket"),
            filled_volume=float(record.payload.get("filled") or 0),
            price=float(record.payload.get("executed_price") or 0),
            message=message or str(record.payload.get("comment") or ""),
        )

    def _require_enabled(self) -> None:
        if not self.settings.demo_execution_enabled:
            raise ConfigurationError("La ejecución MT5 demo está desactivada.")
        if self.settings.allow_real_trading:
            raise ConfigurationError("La ejecución MT5 real está prohibida.")


def _retcode_status(response: dict, broker) -> str:
    mt5 = broker._mt5()
    retcode = int(response.get("retcode", -1))
    if retcode == getattr(mt5, "TRADE_RETCODE_DONE", 10009):
        return OrderStatus.FILLED.value
    if retcode == getattr(mt5, "TRADE_RETCODE_PLACED", 10008):
        return OrderStatus.OPEN.value
    if retcode == getattr(mt5, "TRADE_RETCODE_DONE_PARTIAL", 10010):
        return OrderStatus.PARTIALLY_FILLED.value
    return OrderStatus.REJECTED.value


def _remote_state_status(remote: dict, broker) -> str:
    state = remote.get("state")
    mt5 = broker._mt5()
    if state == getattr(mt5, "ORDER_STATE_FILLED", 4):
        return OrderStatus.FILLED.value
    if state == getattr(mt5, "ORDER_STATE_CANCELED", 2):
        return OrderStatus.CANCELLED.value
    if state in {
        getattr(mt5, "ORDER_STATE_STARTED", 0),
        getattr(mt5, "ORDER_STATE_PLACED", 1),
        getattr(mt5, "ORDER_STATE_PARTIAL", 3),
    }:
        return OrderStatus.OPEN.value
    return OrderStatus.UNKNOWN.value
