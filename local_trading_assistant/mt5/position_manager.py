from __future__ import annotations

from datetime import timezone

from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.storage.models import Mt5ManagedPositionRecord


class Mt5DemoPositionManager:
    """Manage one existing long position without ever opening a short."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: AppSettings,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings

    def manage(
        self,
        report: ProfessionalScanReport,
        *,
        broker,
        execution,
        notifier=None,
    ) -> dict:
        configured = self.settings.mt5_position_management
        if not configured.enabled:
            return {"action": "POSITION_MANAGEMENT_DISABLED"}
        if configured.allow_short_entries:
            raise ConfigurationError("Las ventas en corto están prohibidas.")

        positions = broker.open_positions()
        if not positions:
            closed = self._mark_missing_positions_closed(broker)
            if closed:
                return closed[0]
            return {"action": "NO_POSITION"}
        if len(positions) != 1:
            reason = (
                "MT5 contiene más de una posición; gestión automática detenida."
            )
            execution.halt(reason)
            raise ConfigurationError(reason)

        position = positions[0]
        mt5 = broker._mt5()
        buy_type = int(getattr(mt5, "POSITION_TYPE_BUY", 0))
        if int(position.get("type", buy_type)) != buy_type:
            reason = "Se detectó una posición corta; está prohibida."
            execution.halt(reason)
            raise ConfigurationError(reason)

        ticket = str(position.get("ticket") or position.get("identifier") or "")
        symbol = str(position.get("symbol") or "")
        entry = float(position.get("price_open") or 0)
        volume = float(position.get("volume") or 0)
        remote_stop = float(position.get("sl") or 0)
        take_profit = float(position.get("tp") or 0)
        magic = int(position.get("magic") or 0)
        if not ticket or not symbol or entry <= 0 or volume <= 0:
            reason = "La posición MT5 no contiene datos completos."
            execution.halt(reason)
            raise ConfigurationError(reason)
        if magic != self.settings.mt5.magic_number:
            reason = (
                "La posición abierta no fue creada por Local Trading Assistant; "
                "no se modificará automáticamente."
            )
            execution.halt(reason)
            raise ConfigurationError(reason)
        existing_record = self._get_record(ticket)
        if remote_stop <= 0 or (
            existing_record is None and remote_stop >= entry
        ):
            reason = "La compra MT5 no tiene un stop loss inicial válido."
            execution.halt(reason)
            raise ConfigurationError(reason)
        if take_profit <= entry:
            reason = "La compra MT5 no tiene un take profit válido."
            execution.halt(reason)
            raise ConfigurationError(reason)

        ticker = broker.ticker(symbol)
        bid = float(ticker["bid"])
        record = self._load_or_create(
            ticket=ticket,
            symbol=symbol,
            entry=entry,
            volume=volume,
            stop=remote_stop,
            take_profit=take_profit,
            bid=bid,
        )
        constraints = broker.constraints(symbol)
        point = float(constraints["point"])
        tolerance = max(point / 2, 1e-12)
        if remote_stop + tolerance < record.current_stop:
            reason = (
                "El stop remoto fue reducido respecto al stop protegido; "
                "no se permite ampliar la pérdida."
            )
            execution.halt(reason)
            self._set_status(ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason)
        if remote_stop > record.current_stop:
            self._raise_stored_stop(ticket, remote_stop)
            record.current_stop = remote_stop

        analysis = next(
            (item for item in report.analyses if item.symbol == symbol),
            None,
        )
        if analysis is not None and self._opposite_signal_is_valid(analysis):
            return self._close_for_opposite_signal(
                record,
                analysis,
                bid=bid,
                broker=broker,
                execution=execution,
                notifier=notifier,
            )

        atr = (
            float(analysis.indicators.get("atr") or 0)
            if analysis is not None
            else 0
        )
        return self._protect_position(
            record,
            bid=bid,
            atr=atr,
            point=point,
            minimum_stop_points=int(constraints["minimum_stop_points"]),
            price_precision=int(constraints["price_precision"]),
            broker=broker,
            execution=execution,
            notifier=notifier,
        )

    def active_state(self) -> dict | None:
        with self.session_factory() as session:
            records = (
                session.query(Mt5ManagedPositionRecord)
                .filter(
                    Mt5ManagedPositionRecord.status.in_(
                        ["OPEN", "CLOSE_PENDING", "UNKNOWN"]
                    )
                )
                .order_by(Mt5ManagedPositionRecord.updated_at.desc())
                .all()
            )
        if not records:
            return None
        item = records[0]
        return {
            "ticket": item.ticket,
            "symbol": item.symbol,
            "entry_price": item.entry_price,
            "volume": item.volume,
            "initial_stop": item.initial_stop,
            "current_stop": item.current_stop,
            "take_profit": item.take_profit,
            "highest_price": item.highest_price,
            "break_even_activated": item.break_even_activated,
            "status": item.status,
            "close_reason": item.close_reason,
            "updated_at": item.updated_at,
        }

    def _protect_position(
        self,
        record,
        *,
        bid: float,
        atr: float,
        point: float,
        minimum_stop_points: int,
        price_precision: int,
        broker,
        execution,
        notifier,
    ) -> dict:
        risk = record.entry_price - record.initial_stop
        if risk <= 0:
            reason = "La distancia de riesgo original no es válida."
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason)
        profit_r = (bid - record.entry_price) / risk
        highest = max(record.highest_price, bid)
        self._update_highest(record.ticket, highest)
        if (
            profit_r
            < self.settings.mt5_position_management.break_even_activation_r
            or atr <= 0
        ):
            return {
                "action": "POSITION_MONITORED",
                "symbol": record.symbol,
                "profit_r": profit_r,
                "stop_loss": record.current_stop,
            }

        trailing_candidate = (
            bid
            - atr
            * self.settings.mt5_position_management.trailing_atr_multiple
        )
        target = max(record.current_stop, record.entry_price, trailing_candidate)
        maximum_valid_stop = bid - max(point * minimum_stop_points, point)
        target = min(target, maximum_valid_stop)
        target = round(target, price_precision)
        minimum_improvement = (
            point
            * self.settings.mt5_position_management.minimum_stop_improvement_points
        )
        if target < record.current_stop - 1e-12:
            reason = "El cálculo intentó reducir el stop; modificación bloqueada."
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason)
        if target < record.current_stop + minimum_improvement:
            return {
                "action": "POSITION_MONITORED",
                "symbol": record.symbol,
                "profit_r": profit_r,
                "stop_loss": record.current_stop,
            }

        action_key = f"SL|{record.ticket}|{target:.{price_precision}f}"
        if record.last_action_key == action_key:
            return {
                "action": "STOP_ALREADY_REQUESTED",
                "symbol": record.symbol,
                "stop_loss": record.current_stop,
            }
        self._reserve_action(record.ticket, action_key)
        try:
            result = broker.modify_position_stop(
                ticket=record.ticket,
                symbol=record.symbol,
                stop_loss=target,
                take_profit=record.take_profit,
            )
        except Exception as exc:
            reason = (
                "Estado dudoso al modificar el stop; no se repetirá la solicitud."
            )
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason) from exc
        if result.get("stage") == "CHECK":
            self._set_status(
                record.ticket,
                "OPEN",
                str(result.get("comment") or "MT5 rechazó el nuevo stop."),
            )
            return {
                "action": "STOP_REJECTED",
                "symbol": record.symbol,
                "reason": str(result.get("comment") or ""),
            }
        if int(result.get("retcode", -1)) != getattr(
            broker._mt5(), "TRADE_RETCODE_DONE", 10009
        ):
            reason = "Resultado dudoso después de modificar el stop."
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason)
        self._confirm_stop(record.ticket, target)
        if notifier is not None:
            notifier.send(
                f"MT5 DEMO · protección {record.symbol}",
                (
                    f"Stop elevado a {target:g}; nunca se amplió la pérdida. "
                    f"Ganancia actual aproximada: {profit_r:.2f}R."
                ),
                self.settings.notifications.review_url,
            )
        return {
            "action": "STOP_RAISED",
            "symbol": record.symbol,
            "stop_loss": target,
            "profit_r": profit_r,
        }

    def _close_for_opposite_signal(
        self,
        record,
        analysis,
        *,
        bid: float,
        broker,
        execution,
        notifier,
    ) -> dict:
        timestamp = analysis.timestamp.astimezone(timezone.utc).isoformat()
        action_key = f"CLOSE|{record.ticket}|{timestamp}"
        if record.last_action_key == action_key or record.status == "CLOSE_PENDING":
            return {
                "action": "CLOSE_ALREADY_REQUESTED",
                "symbol": record.symbol,
            }
        self._reserve_close(record.ticket, action_key)
        try:
            result = broker.close_long_position(
                ticket=record.ticket,
                symbol=record.symbol,
                volume=record.volume,
                bid=bid,
            )
        except Exception as exc:
            reason = (
                "Estado dudoso al cerrar la compra; no se enviará otro cierre."
            )
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason) from exc
        if result.get("stage") == "CHECK":
            self._set_status(
                record.ticket,
                "OPEN",
                str(result.get("comment") or "MT5 rechazó el cierre."),
            )
            return {
                "action": "CLOSE_REJECTED",
                "symbol": record.symbol,
                "reason": str(result.get("comment") or ""),
            }
        if int(result.get("retcode", -1)) != getattr(
            broker._mt5(), "TRADE_RETCODE_DONE", 10009
        ):
            reason = "Resultado dudoso después de solicitar el cierre."
            execution.halt(reason)
            self._set_status(record.ticket, "UNKNOWN", reason)
            raise ConfigurationError(reason)
        reason = (
            f"Compra cerrada por señal bajista {analysis.bearish_score:.0f}/100 "
            f"con calidad {analysis.quality_score:.0f}/100."
        )
        settlement = self._closed_result(broker, record.ticket)
        self._set_status(record.ticket, "CLOSED", reason)
        if notifier is not None:
            notifier.send(
                f"MT5 DEMO · compra cerrada {record.symbol}",
                reason + " No se abrió una venta en corto.",
                self.settings.notifications.review_url,
            )
        return {
            "action": "LONG_CLOSED",
            "symbol": record.symbol,
            "reason": reason,
            "ticket": record.ticket,
            **settlement,
        }

    def _opposite_signal_is_valid(self, analysis) -> bool:
        configured = self.settings.mt5_position_management
        return bool(
            analysis.action == SignalAction.SELL
            and analysis.bearish_score >= configured.opposite_signal_score
            and analysis.quality_score >= configured.opposite_signal_quality
        )

    def _load_or_create(
        self,
        *,
        ticket: str,
        symbol: str,
        entry: float,
        volume: float,
        stop: float,
        take_profit: float,
        bid: float,
    ):
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            if record is None:
                record = Mt5ManagedPositionRecord(
                    ticket=ticket,
                    symbol=symbol,
                    entry_price=entry,
                    volume=volume,
                    initial_stop=stop,
                    current_stop=stop,
                    take_profit=take_profit,
                    highest_price=max(entry, bid),
                    break_even_activated=stop >= entry,
                    status="OPEN",
                )
                session.add(record)
            session.flush()
            session.refresh(record)
            return record

    def _get_record(self, ticket: str):
        with self.session_factory() as session:
            return session.get(Mt5ManagedPositionRecord, ticket)

    def _mark_missing_positions_closed(self, broker) -> list[dict]:
        closed: list[dict] = []
        with self.session_factory.begin() as session:
            records = (
                session.query(Mt5ManagedPositionRecord)
                .filter(Mt5ManagedPositionRecord.status == "OPEN")
                .all()
            )
            for record in records:
                settlement = self._closed_result(broker, record.ticket)
                exit_price = settlement.get("exit_price")
                tolerance = max(abs(record.entry_price) * 1e-6, 1e-9)
                if (
                    exit_price is not None
                    and float(exit_price) <= record.current_stop + tolerance
                ):
                    close_reason = "Stop loss confirmado por MT5."
                elif (
                    exit_price is not None
                    and float(exit_price) >= record.take_profit - tolerance
                ):
                    close_reason = "Take profit confirmado por MT5."
                else:
                    close_reason = (
                        "MT5 confirmó que la posición ya no está abierta; "
                        "el cierre pudo ser manual o ejecutado por el broker."
                    )
                record.status = "CLOSED_REMOTE"
                record.close_reason = close_reason
                closed.append(
                    {
                        "action": "POSITION_CLOSED_REMOTE",
                        "symbol": record.symbol,
                        "ticket": record.ticket,
                        "reason": record.close_reason,
                        **settlement,
                    }
                )
        return closed

    @staticmethod
    def _closed_result(broker, ticket: str) -> dict:
        method = getattr(broker, "closed_position_result", None)
        if method is None:
            return {"realized_profit": None, "exit_price": None}
        try:
            return method(ticket)
        except Exception:
            return {"realized_profit": None, "exit_price": None}

    def _update_highest(self, ticket: str, value: float) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.highest_price = max(record.highest_price, value)

    def _raise_stored_stop(self, ticket: str, value: float) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.current_stop = max(record.current_stop, value)
            record.break_even_activated = (
                record.current_stop >= record.entry_price
            )

    def _reserve_action(self, ticket: str, action_key: str) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.last_action_key = action_key

    def _reserve_close(self, ticket: str, action_key: str) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.last_action_key = action_key
            record.status = "CLOSE_PENDING"

    def _confirm_stop(self, ticket: str, value: float) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.current_stop = value
            record.break_even_activated = value >= record.entry_price
            record.status = "OPEN"
            record.close_reason = ""

    def _set_status(self, ticket: str, status: str, reason: str) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ManagedPositionRecord, ticket)
            record.status = status
            record.close_reason = reason
