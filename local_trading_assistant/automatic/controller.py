from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.assisted.service import AssistedTradingService
from local_trading_assistant.automatic.models import ReadinessReport
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.execution.execution_engine import SandboxExecutionEngine
from local_trading_assistant.storage.models import AutomaticStateRecord

AUTOMATIC_UNLOCK_PHRASE = "DESBLOQUEAR MODO AUTOMATICO"
AUTOMATIC_RESET_PHRASE = "RESTABLECER MODO AUTOMATICO"


class AutomaticController:
    """Un ciclo automático requiere un desbloqueo global y gates vigentes."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        assisted: AssistedTradingService,
        execution: SandboxExecutionEngine,
        settings: AppSettings,
    ) -> None:
        self.session_factory = session_factory
        self.assisted = assisted
        self.execution = execution
        self.settings = settings
        with self.session_factory.begin() as session:
            if session.get(AutomaticStateRecord, "sandbox") is None:
                session.add(
                    AutomaticStateRecord(
                        environment="sandbox",
                        unlocked=False,
                        emergency_stop=False,
                        reason="Bloqueado por defecto.",
                    )
                )

    def status(self) -> dict:
        with self.session_factory() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            unlocked_at = state.unlocked_at
            expired = bool(
                state.unlocked
                and unlocked_at is not None
                and datetime.now(timezone.utc)
                > _as_utc(unlocked_at)
                + timedelta(
                    minutes=self.settings.automatic.unlock_timeout_minutes
                )
            )
        if expired:
            self.lock("El desbloqueo automático caducó.")
        with self.session_factory() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            return {
                "unlocked": state.unlocked,
                "emergency_stop": state.emergency_stop,
                "reason": state.reason,
                "unlocked_at": state.unlocked_at,
                "last_cycle_at": state.last_cycle_at,
                "armed": bool(
                    state.unlocked
                    and not state.emergency_stop
                    and self.settings.automatic.enabled
                    and self.settings.live_trading
                ),
            }

    def unlock(
        self, phrase: str, readiness: ReadinessReport
    ) -> dict:
        reasons = self._gate_failures(readiness)
        if phrase != AUTOMATIC_UNLOCK_PHRASE:
            reasons.insert(0, "Frase de desbloqueo incorrecta.")
        if reasons:
            self.lock("; ".join(reasons))
            return {"unlocked": False, "reason": "; ".join(reasons)}
        now = datetime.now(timezone.utc)
        with self.session_factory.begin() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            if state.emergency_stop:
                return {
                    "unlocked": False,
                    "reason": "La emergencia debe restablecerse manualmente.",
                }
            state.unlocked = True
            state.reason = "Desbloqueado manualmente para sandbox."
            state.unlocked_at = now
        return {"unlocked": True, "reason": ""}

    def run_cycle(
        self,
        signal: TradingSignal,
        readiness: ReadinessReport,
        now: datetime | None = None,
    ):
        now = now or datetime.now(timezone.utc)
        failures = self._gate_failures(readiness)
        status = self.status()
        if failures or not status["armed"]:
            reason = "; ".join(failures) or "Modo automático bloqueado."
            self.lock(reason)
            raise ConfigurationError(reason)
        last_cycle = status["last_cycle_at"]
        if last_cycle is not None:
            last_cycle = _as_utc(last_cycle)
            next_cycle = last_cycle + timedelta(
                seconds=self.settings.automatic.cycle_cooldown_seconds
            )
            if now < next_cycle:
                raise ConfigurationError("El ciclo automático está en cooldown.")
        proposal = self.assisted.prepare(signal, now=now)
        if proposal.status == "PREPARED":
            proposal = self.assisted.confirm(
                proposal.id, proposal.confirmation_phrase, now=now
            )
        with self.session_factory.begin() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            state.last_cycle_at = now
            if proposal.status == "UNKNOWN":
                state.unlocked = False
                state.reason = "Orden con estado desconocido."
        return proposal

    def emergency_stop(self) -> dict:
        with self.session_factory.begin() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            state.emergency_stop = True
            state.unlocked = False
            state.reason = "Parada de emergencia automática."
        return self.execution.emergency_stop()

    def clear_emergency(self, phrase: str) -> bool:
        if phrase != AUTOMATIC_RESET_PHRASE:
            return False
        if self.execution.state()["halted"]:
            return False
        with self.session_factory.begin() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            state.emergency_stop = False
            state.unlocked = False
            state.reason = "Emergencia restablecida; requiere nuevo desbloqueo."
        return True

    def lock(self, reason: str) -> None:
        with self.session_factory.begin() as session:
            state = session.get(AutomaticStateRecord, "sandbox")
            state.unlocked = False
            state.reason = reason

    def _gate_failures(self, readiness: ReadinessReport) -> list[str]:
        failures = []
        if not self.settings.automatic.enabled:
            failures.append("automatic.enabled debe ser true.")
        if not self.settings.live_trading:
            failures.append("LIVE_TRADING debe ser true.")
        if not self.settings.sandbox.enabled:
            failures.append("Sandbox debe estar habilitado.")
        if not self.settings.assisted.enabled:
            failures.append("Modo asistido debe estar habilitado.")
        if self.settings.automatic.environment != "sandbox":
            failures.append("Fase 6 solo admite entorno sandbox.")
        if not readiness.ready:
            failures.append("No se cumplen todos los criterios de preparación.")
        if self.execution.state()["halted"]:
            failures.append("El motor sandbox está detenido.")
        return failures


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
