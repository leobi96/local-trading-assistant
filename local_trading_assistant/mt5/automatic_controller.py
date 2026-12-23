from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.analysis.professional_engine import (
    ProfessionalAnalysisEngine,
)
from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import OrderStatus, SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.mt5.execution_engine import (
    MT5_DEMO_RESUME_CONFIRMATION,
)
from local_trading_assistant.storage.models import (
    ExecutionStateRecord,
    Mt5AutomationStateRecord,
    Mt5DecisionRecord,
    OrderRecord,
)

MT5_AUTOMATIC_UNLOCK_PHRASE = "ACTIVAR AUTOMATICO MT5 DEMO"
MT5_AUTOMATIC_RECOVERY_PHRASE = "RESTABLECER AUTOMATICO MT5 DEMO"


class Mt5AutomaticController:
    def __init__(
        self, session_factory: sessionmaker[Session], settings: AppSettings
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        today = datetime.now(timezone.utc).date().isoformat()
        with self.session_factory.begin() as session:
            if session.get(Mt5AutomationStateRecord, 1) is None:
                session.add(
                    Mt5AutomationStateRecord(
                        id=1,
                        armed=False,
                        emergency_stop=False,
                        assistance_required=False,
                        reason="Bloqueado por defecto; requiere frase manual.",
                        entries_today=0,
                        entry_date_utc=today,
                    )
                )

    def status(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        self._reset_day(now)
        with self.session_factory() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            expired = bool(
                state.armed
                and state.unlocked_at
                and now
                > _as_utc(state.unlocked_at)
                + timedelta(
                    minutes=self.settings.mt5_automatic.unlock_timeout_minutes
                )
            )
        if expired:
            self.lock("El desbloqueo automático MT5 demo caducó.")
        with self.session_factory() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            return {
                "armed": state.armed,
                "emergency_stop": state.emergency_stop,
                "assistance_required": state.assistance_required,
                "reason": state.reason,
                "active_symbol": state.active_symbol,
                "unlocked_at": state.unlocked_at,
                "last_cycle_at": state.last_cycle_at,
                "worker_heartbeat_at": state.worker_heartbeat_at,
                "worker_online": bool(
                    state.worker_heartbeat_at
                    and now
                    <= _as_utc(state.worker_heartbeat_at)
                    + timedelta(
                        seconds=(
                            self.settings.mt5_automatic.scan_interval_seconds
                            * 2.5
                        )
                    )
                ),
                "last_decision_key": state.last_decision_key,
                "entries_today": state.entries_today,
                "maximum_entries_per_day": (
                    self.settings.mt5_automatic.maximum_entries_per_day
                ),
            }

    def unlock(self, phrase: str) -> dict:
        failures = self._gate_failures()
        if phrase != MT5_AUTOMATIC_UNLOCK_PHRASE:
            failures.insert(0, "Frase de activación incorrecta.")
        status = self.status()
        if status["emergency_stop"] or status["assistance_required"]:
            failures.append("Primero debe resolverse la solicitud de ayuda humana.")
        if failures:
            self.lock("; ".join(failures))
            return {"armed": False, "reason": "; ".join(failures)}
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.armed = True
            state.reason = (
                "Armado para MT5 demo; esperando una vela cerrada con señal BUY."
            )
            state.unlocked_at = datetime.now(timezone.utc)
        return {"armed": True, "reason": ""}

    def process_report(
        self,
        report: ProfessionalScanReport,
        *,
        broker,
        execution,
        assisted,
        notifier,
        capital_eligibility=None,
        candidate_priority: dict[str, int] | None = None,
        now: datetime | None = None,
    ) -> dict:
        now = now or datetime.now(timezone.utc)
        status = self.status(now)
        if not status["armed"]:
            return {"action": "LOCKED", "reason": status["reason"]}
        if execution.state()["halted"]:
            return self.require_assistance(
                "El motor MT5 demo está detenido; reconciliar antes de continuar.",
                notifier=notifier,
            )
        if broker.open_positions():
            self._update_cycle(
                now,
                "Existe una posición MT5 abierta; no se permiten nuevas entradas.",
            )
            return {
                "action": "POSITION_OPEN",
                "reason": "Stop y take profit permanecen gestionados por MT5.",
            }
        if status["entries_today"] >= self.settings.mt5_automatic.maximum_entries_per_day:
            self.lock("Se alcanzó el máximo diario de entradas automáticas.")
            return {
                "action": "DAILY_LIMIT",
                "reason": "Máximo diario alcanzado.",
            }
        technical_candidates = [
            item
            for item in report.analyses
            if item.action == SignalAction.BUY
            and item.bullish_score
            >= self.settings.mt5_automatic.minimum_signal_score
            and item.quality_score
            >= self.settings.mt5_automatic.minimum_quality_score
        ]
        capital_blocked = []
        candidates = []
        for item in technical_candidates:
            capital_status = (
                capital_eligibility.get(item.symbol)
                if capital_eligibility
                else None
            )
            if (
                capital_status is not None
                and not capital_status.affordable
            ):
                capital_blocked.append(
                    {
                        "symbol": item.symbol,
                        "timeframe": item.timeframe,
                        "timestamp": _as_utc(item.timestamp).isoformat(),
                        "score": item.bullish_score,
                        "quality": item.quality_score,
                        "priority": (
                            candidate_priority.get(item.symbol, 0)
                            if candidate_priority
                            else 0
                        ),
                        "minimum_notional": (
                            capital_status.minimum_notional
                        ),
                        "maximum_notional": (
                            capital_status.maximum_notional
                        ),
                        "required_capital": (
                            capital_status.required_capital
                        ),
                        "reason": capital_status.reason,
                    }
                )
            else:
                candidates.append(item)
        if not candidates and capital_blocked:
            best = sorted(
                capital_blocked,
                key=lambda item: (
                    item["priority"],
                    item["score"] * item["quality"],
                ),
                reverse=True,
            )[0]
            capital_key = self._capital_decision_key(best)
            if self._decision_processed(
                capital_key,
                legacy_last_key=None,
            ):
                reason = (
                    "Bloqueo de capital ya registrado para esta vela; "
                    "no se repetirá ni se aumentará el riesgo."
                )
                self._update_cycle(now, reason, best["symbol"])
                return {
                    "action": "HOLD",
                    "symbol": best["symbol"],
                    "reason": reason,
                    "suppressed_capital_block": True,
                }
            reason = (
                f"{best['symbol']} generó BUY, pero su lote mínimo equivale a "
                f"${best['minimum_notional']:,.2f} y el límite actual es "
                f"${best['maximum_notional']:,.2f}. No se aumentó el riesgo."
            )
            self._record_capital_block(capital_key, best, reason)
            self._update_cycle(now, reason, best["symbol"])
            return {
                "action": "CAPITAL_BLOCKED",
                "symbol": best["symbol"],
                "reason": reason,
                "capital_blocked_candidates": capital_blocked,
            }
        if not candidates:
            self._update_cycle(
                now,
                f"Escaneo completado: {len(report.analyses)} instrumentos, sin BUY válida.",
            )
            return {"action": "HOLD", "reason": "No existe señal BUY válida."}
        ranked_candidates = sorted(
            candidates,
            key=lambda item: (
                (
                    candidate_priority.get(item.symbol, 0)
                    if candidate_priority
                    else 0
                ),
                item.bullish_score * item.quality_score,
                item.confidence,
            ),
            reverse=True,
        )
        pending_candidates = [
            (candidate, self._decision_key(candidate))
            for candidate in ranked_candidates
            if not self._decision_processed(
                self._decision_key(candidate),
                legacy_last_key=status["last_decision_key"],
            )
        ]
        if not pending_candidates:
            candidate = ranked_candidates[0]
            self._update_cycle(now, "Las señales de esta vela ya fueron procesadas.")
            return {"action": "DUPLICATE_BAR", "symbol": candidate.symbol}

        blocked_candidates: list[dict] = []
        for candidate, decision_key in pending_candidates:
            self._reserve_decision(
                decision_key,
                candidate.symbol,
                candidate.timeframe,
                candidate.timestamp,
                now,
            )
            signal = ProfessionalAnalysisEngine.to_signal(candidate)
            proposal = assisted.prepare(signal, now=now)
            if proposal.status != "PREPARED":
                self._complete_decision(
                    decision_key, proposal.status, proposal.reason
                )
                blocked_candidates.append(
                    {
                        "symbol": candidate.symbol,
                        "score": candidate.bullish_score,
                        "quality": candidate.quality_score,
                        "reason": proposal.reason,
                    }
                )
                continue

            result = assisted.confirm(
                proposal.id, proposal.confirmation_phrase, now=now
            )
            self._complete_decision(
                decision_key, result.status, result.reason
            )
            if result.status == "SUBMITTED":
                self._increment_entry(now, candidate.symbol)
                notifier.send(
                    f"MT5 DEMO · BUY {candidate.symbol}",
                    (
                        f"Entrada demo enviada. Volumen {result.volume:g}, "
                        f"SL {result.stop_loss:g}, TP {result.take_profit:g}. "
                        "Supervise el ticket y use la parada de emergencia ante dudas."
                    ),
                    self.settings.notifications.review_url,
                )
                return {
                    "action": "SUBMITTED",
                    "symbol": candidate.symbol,
                    "proposal_id": result.id,
                    "order_status": result.order_status,
                    "entry_price": getattr(
                        result, "entry_price", candidate.price
                    ),
                    "volume": getattr(result, "volume", None),
                    "stop_loss": getattr(result, "stop_loss", None),
                    "take_profit": getattr(result, "take_profit", None),
                    "risk_dollars": getattr(result, "risk_dollars", None),
                    "risk_percentage": getattr(
                        result, "risk_percentage", None
                    ),
                    "skipped_candidates": blocked_candidates,
                }
            if result.status in {"UNKNOWN", "REJECTED"}:
                return self.require_assistance(
                    (
                        f"{candidate.symbol}: resultado {result.status}. "
                        f"{result.reason} No enviar otra orden."
                    ),
                    symbol=candidate.symbol,
                    notifier=notifier,
                )
            self._update_cycle(
                now,
                f"{candidate.symbol}: propuesta {result.status}; no hubo envío.",
                candidate.symbol,
            )
            return {
                "action": result.status,
                "symbol": candidate.symbol,
                "reason": result.reason,
            }

        first = blocked_candidates[0]
        summary = "; ".join(
            f"{item['symbol']}: {item['reason']}"
            for item in blocked_candidates[:3]
        )
        message = (
            f"{len(blocked_candidates)} señales BUY fueron bloqueadas. "
            f"{summary} No aumente el riesgo."
        )
        notifier.send(
            "MT5 Demo · compras bloqueadas",
            message,
            self.settings.notifications.review_url,
        )
        self._update_cycle(now, message, first["symbol"])
        return {
            "action": "BLOCKED",
            "symbol": first["symbol"],
            "reason": message,
            "blocked_candidates": blocked_candidates,
        }

    def require_assistance(
        self, reason: str, *, symbol: str | None = None, notifier=None
    ) -> dict:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.armed = False
            state.emergency_stop = True
            state.assistance_required = True
            state.reason = reason
            state.active_symbol = symbol
        if notifier is not None:
            notifier.send(
                "MT5 Demo · AYUDA HUMANA REQUERIDA",
                (
                    f"{reason} Abra MT5, revise posiciones y órdenes, reconcilie "
                    "el ticket y no reactive hasta conocer el estado final."
                ),
                self.settings.notifications.review_url,
            )
        return {"action": "ASSISTANCE_REQUIRED", "reason": reason, "symbol": symbol}

    def emergency_stop(self, reason: str = "Parada manual de emergencia.") -> None:
        self.require_assistance(reason)

    def heartbeat(self, now: datetime | None = None) -> None:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.worker_heartbeat_at = now or datetime.now(timezone.utc)

    def recover(self, phrase: str) -> bool:
        if phrase != MT5_AUTOMATIC_RECOVERY_PHRASE:
            return False
        with self.session_factory() as session:
            unknown = session.scalar(
                select(OrderRecord).where(
                    OrderRecord.status == OrderStatus.UNKNOWN.value,
                    OrderRecord.payload["environment"].as_string() == "mt5_demo",
                )
            )
            execution = session.get(ExecutionStateRecord, "mt5_demo")
        if unknown is not None or (execution and execution.halted):
            return False
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.armed = False
            state.emergency_stop = False
            state.assistance_required = False
            state.reason = "Recuperado; requiere una nueva activación manual."
            state.active_symbol = None
        return True

    def recover_reconciled(self, phrase: str, *, broker, execution) -> dict:
        if phrase != MT5_AUTOMATIC_RECOVERY_PHRASE:
            return {
                "recovered": False,
                "reason": "Frase de recuperación incorrecta.",
            }
        if broker.open_positions():
            return {
                "recovered": False,
                "reason": (
                    "MT5 todavía contiene una posición abierta; no se "
                    "restableció ningún control."
                ),
            }
        if not execution.resume(MT5_DEMO_RESUME_CONFIRMATION):
            return {
                "recovered": False,
                "reason": (
                    "Persiste una orden UNKNOWN; reconcilie su ticket antes "
                    "de reanudar."
                ),
            }
        if not self.recover(phrase):
            return {
                "recovered": False,
                "reason": (
                    "El estado automático no pudo limpiarse después de "
                    "reanudar el motor."
                ),
            }
        return {
            "recovered": True,
            "reason": (
                "Motor MT5 demo y automático recuperados; permanecen "
                "bloqueados hasta una nueva activación."
            ),
        }

    def lock(self, reason: str) -> None:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.armed = False
            state.reason = reason

    def _gate_failures(self) -> list[str]:
        failures = []
        if not self.settings.mt5.enabled:
            failures.append("MT5 debe estar habilitado.")
        if not self.settings.mt5.demo_execution_enabled:
            failures.append("La ejecución MT5 demo debe estar habilitada.")
        if not self.settings.professional.enabled:
            failures.append("El análisis profesional debe estar habilitado.")
        if not self.settings.notifications.enabled:
            failures.append("Las notificaciones deben estar habilitadas.")
        if not self.settings.mt5_automatic.enabled:
            failures.append("mt5_automatic.enabled debe ser true.")
        if self.settings.mt5_automatic.environment != "demo":
            failures.append("Solo se admite el entorno demo.")
        if (
            self.settings.mt5.allow_real_trading
            or self.settings.mt5_automatic.allow_real_trading
        ):
            failures.append("El trading real MT5 está prohibido.")
        return failures

    def _update_cycle(
        self, now: datetime, reason: str, symbol: str | None = None
    ) -> None:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.last_cycle_at = now
            state.reason = reason
            state.active_symbol = symbol

    @staticmethod
    def _decision_key(candidate) -> str:
        return (
            f"{candidate.symbol}|{candidate.timeframe}|"
            f"{candidate.timestamp.astimezone(timezone.utc).isoformat()}"
        )

    def _decision_processed(
        self, key: str, *, legacy_last_key: str | None
    ) -> bool:
        if key == legacy_last_key:
            return True
        with self.session_factory() as session:
            return session.get(Mt5DecisionRecord, key) is not None

    @staticmethod
    def _capital_decision_key(candidate: dict) -> str:
        timestamp = _as_utc_value(candidate["timestamp"])
        return (
            f"CAPITAL|{candidate['symbol']}|{candidate['timeframe']}|"
            f"{timestamp.isoformat()}"
        )

    def _record_capital_block(
        self,
        key: str,
        candidate: dict,
        reason: str,
    ) -> None:
        with self.session_factory.begin() as session:
            if session.get(Mt5DecisionRecord, key) is None:
                session.add(
                    Mt5DecisionRecord(
                        decision_key=key,
                        symbol=candidate["symbol"],
                        timeframe=candidate["timeframe"],
                        signal_timestamp=_as_utc_value(
                            candidate["timestamp"]
                        ),
                        status="CAPITAL_BLOCKED",
                        reason=reason,
                    )
                )

    def _reserve_decision(
        self,
        key: str,
        symbol: str,
        timeframe: str,
        signal_timestamp: datetime,
        now: datetime,
    ) -> None:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.last_decision_key = key
            state.last_cycle_at = now
            state.active_symbol = symbol
            state.reason = f"Procesando señal BUY cerrada de {symbol}."
            if session.get(Mt5DecisionRecord, key) is None:
                session.add(
                    Mt5DecisionRecord(
                        decision_key=key,
                        symbol=symbol,
                        timeframe=timeframe,
                        signal_timestamp=signal_timestamp,
                        status="RESERVED",
                    )
                )

    def _complete_decision(
        self, key: str, status: str, reason: str
    ) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5DecisionRecord, key)
            if record is not None:
                record.status = status
                record.reason = reason

    def _increment_entry(self, now: datetime, symbol: str) -> None:
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            state.entries_today += 1
            state.last_cycle_at = now
            state.active_symbol = symbol
            state.reason = f"Entrada automática demo enviada para {symbol}."

    def _reset_day(self, now: datetime) -> None:
        today = now.date().isoformat()
        with self.session_factory.begin() as session:
            state = session.get(Mt5AutomationStateRecord, 1)
            if state.entry_date_utc != today:
                state.entry_date_utc = today
                state.entries_today = 0


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _as_utc_value(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return _as_utc(value)
