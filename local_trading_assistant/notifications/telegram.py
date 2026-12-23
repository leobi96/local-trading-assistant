from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import NotificationSettings
from local_trading_assistant.core.exceptions import NotificationError
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import TelegramCredentialStore
from local_trading_assistant.storage.repositories import (
    MobileNotificationRepository,
)

logger = logging.getLogger(__name__)


class TelegramTransport(Protocol):
    def send_message(
        self,
        *,
        api_base: str,
        token: str,
        chat_id: str,
        title: str,
        body: str,
        timeout: int,
    ) -> str | None: ...

    def discover_chat_id(
        self, *, api_base: str, token: str, timeout: int
    ) -> str: ...


class UrllibTelegramTransport:
    """Cliente HTTPS mínimo; nunca incluye el token en mensajes de error."""

    def send_message(
        self,
        *,
        api_base: str,
        token: str,
        chat_id: str,
        title: str,
        body: str,
        timeout: int,
    ) -> str | None:
        payload = {
            "chat_id": chat_id,
            "text": f"{title}\n\n{body}"[:4096],
            "disable_web_page_preview": True,
        }
        response = self._post(
            api_base, token, "sendMessage", payload, timeout=timeout
        )
        result = response.get("result") or {}
        message_id = result.get("message_id")
        return str(message_id) if message_id is not None else None

    def discover_chat_id(
        self, *, api_base: str, token: str, timeout: int
    ) -> str:
        response = self._post(
            api_base,
            token,
            "getUpdates",
            {"limit": 100, "allowed_updates": ["message"]},
            timeout=timeout,
        )
        for update in reversed(response.get("result") or []):
            message = update.get("message") or {}
            chat = message.get("chat") or {}
            chat_id = chat.get("id")
            if chat_id is not None and chat.get("type") == "private":
                return str(chat_id)
        raise NotificationError(
            "No se encontró un chat privado. Abra el bot en Telegram, pulse "
            "Start y vuelva a intentar."
        )

    @staticmethod
    def _post(
        api_base: str,
        token: str,
        method: str,
        payload: dict,
        *,
        timeout: int,
    ) -> dict:
        if api_base.rstrip("/") != "https://api.telegram.org":
            raise NotificationError("El dominio de Telegram no está permitido.")
        request = Request(
            f"{api_base}/bot{token}/{method}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise NotificationError(
                "Telegram no respondió correctamente; el aviso quedó pendiente."
            ) from exc
        if not decoded.get("ok"):
            raise NotificationError(
                "Telegram rechazó la solicitud; revise el token y el chat."
            )
        return decoded


class TelegramNotificationService:
    IMPORTANT_ACTIONS = {
        "SUBMITTED",
        "STOP_RAISED",
        "LONG_CLOSED",
        "POSITION_CLOSED_REMOTE",
        "BLOCKED",
        "ASSISTANCE_REQUIRED",
        "AUTHORIZATION_EXPIRED",
        "CONNECTION_RETRY",
        "CONNECTION_RECOVERED",
        "DAILY_LIMIT",
        "ERROR",
        "PREORDER_RETRY",
    }

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: NotificationSettings,
        *,
        credential_store: TelegramCredentialStore | None = None,
        transport: TelegramTransport | None = None,
    ) -> None:
        self.settings = settings
        self.repository = MobileNotificationRepository(session_factory)
        self.credentials = credential_store or TelegramCredentialStore()
        self.transport = transport or UrllibTelegramTransport()

    def publish_cycle(
        self,
        event_id: int,
        result: dict,
        *,
        now: datetime | None = None,
    ) -> dict:
        now = now or datetime.now(timezone.utc)
        if not self.settings.telegram_enabled:
            return {"queued": 0, "sent": 0, "failed": 0}
        action = str(result.get("action") or "UNKNOWN")
        queued = 0
        if action in self.IMPORTANT_ACTIONS:
            title, body, priority = _format_cycle_message(result)
            event_key = (
                "mt5-authorization-expired:"
                f"{result.get('authorization_id', 'desconocida')}"
                if action == "AUTHORIZATION_EXPIRED"
                else (
                    f"mt5-connection-{action.lower()}:"
                    f"{result.get('outage_id', 'desconocida')}"
                    if action in {"CONNECTION_RETRY", "CONNECTION_RECOVERED"}
                    else f"mt5-cycle:{event_id}"
                )
            )
            self.repository.enqueue(
                event_key=event_key,
                event_type=action,
                title=title,
                body=body,
                priority=priority,
                now=now,
            )
            queued += 1
        elif self._heartbeat_due(now):
            self.repository.enqueue(
                event_key=f"mt5-heartbeat:{now:%Y%m%d%H%M}",
                event_type="WORKER_HEARTBEAT",
                title="💓 MT5 DEMO · BOT EN LÍNEA",
                body=(
                    f"Último ciclo: {action}. "
                    "El worker continúa evaluando y los controles de riesgo "
                    "permanecen activos."
                ),
                priority="low",
                now=now,
            )
            queued += 1
        outcome = self.flush_due(now=now)
        outcome["queued"] = queued
        return outcome

    def queue_test(self, *, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        notification_id = self.repository.enqueue(
            event_key=f"telegram-test:{uuid4()}",
            event_type="TEST",
            title="✅ LOCAL TRADING ASSISTANT · PRUEBA",
            body=(
                "Telegram quedó conectado correctamente. Los avisos corresponden "
                "únicamente a la cuenta MT5 demo."
            ),
            priority="normal",
            now=now,
        )
        outcome = self.flush_due(now=now)
        outcome["notification_id"] = notification_id
        return outcome

    def publish_funnel(
        self,
        event_id: int,
        funnel: dict,
        *,
        timezone_name: str,
        report_hour: int,
        now: datetime | None = None,
    ) -> dict:
        now = now or datetime.now(timezone.utc)
        if not self.settings.telegram_enabled or not funnel.get("enabled"):
            return {"queued": 0, "sent": 0, "failed": 0}
        queued = 0
        for symbol in funnel.get("new_m15_symbols") or []:
            self.repository.enqueue(
                event_key=f"mt5-funnel-m15:{event_id}:{symbol}",
                event_type="M15_WAITING_M5",
                title=f"🟡 MT5 DEMO · {symbol} ESPERA M5",
                body=(
                    "Capital, puntuación, contexto superior y M15 avanzaron. "
                    "Todavía no existe una orden: falta el disparo M5 y la "
                    "revisión completa de riesgo."
                ),
                priority="normal",
                now=now,
            )
            queued += 1
        local_now = now.astimezone(ZoneInfo(timezone_name))
        if funnel.get("low_coverage"):
            self.repository.enqueue(
                event_key=f"mt5-low-coverage:{local_now:%Y%m%d}",
                event_type="LOW_MARKET_COVERAGE",
                title="🟠 MT5 DEMO · COBERTURA BAJA",
                body=(
                    f"Mercados disponibles: {funnel.get('live_markets', 0)}/"
                    f"{funnel.get('total_markets', 0)}. El worker sigue en "
                    "línea y no usará símbolos cerrados o con datos atrasados."
                ),
                priority="low",
                now=now,
            )
            queued += 1
        if local_now.hour >= report_hour:
            reached = funnel.get("reached") or {}
            blockers = funnel.get("blocked_by") or {}
            top_blocker = next(iter(blockers), "sin bloqueos registrados")
            self.repository.enqueue(
                event_key=f"mt5-daily-funnel:{local_now:%Y%m%d}",
                event_type="DAILY_FUNNEL_REPORT",
                title="📊 MT5 DEMO · INFORME DIARIO",
                body=(
                    f"Oportunidades únicas: "
                    f"{funnel.get('unique_opportunities', 0)}. "
                    f"M15: {reached.get('M15_CONFIRMED', 0)}; "
                    f"M5: {reached.get('M5_TRIGGERED', 0)}; "
                    f"órdenes: {reached.get('ORDER_SUBMITTED', 0)}. "
                    f"Principal bloqueo: {top_blocker}."
                ),
                priority="low",
                now=now,
            )
            queued += 1
        outcome = self.flush_due(now=now)
        outcome["queued"] = queued
        return outcome

    def discover_and_save_chat(self) -> str:
        credentials = self.credentials.load()
        if credentials is None:
            raise NotificationError("Primero guarde el token de Telegram.")
        chat_id = self.transport.discover_chat_id(
            api_base=self.settings.telegram_api_base,
            token=credentials.token,
            timeout=self.settings.telegram_timeout_seconds,
        )
        self.credentials.save_chat_id(chat_id)
        return chat_id

    def flush_due(self, *, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        outcome = {"sent": 0, "failed": 0, "pending_credentials": 0}
        credentials = self.credentials.load()
        pending = self.repository.due(now=now)
        if (
            credentials is None
            or not credentials.chat_id
            or not self.settings.telegram_enabled
        ):
            outcome["pending_credentials"] = len(pending)
            return outcome
        for item in pending:
            try:
                message_id = self.transport.send_message(
                    api_base=self.settings.telegram_api_base,
                    token=credentials.token,
                    chat_id=credentials.chat_id,
                    title=item["title"],
                    body=item["body"],
                    timeout=self.settings.telegram_timeout_seconds,
                )
            except Exception as exc:
                safe_error = redact_secrets(exc, [credentials.token])
                self.repository.mark_failed_attempt(
                    item["id"],
                    safe_error,
                    maximum_attempts=self.settings.telegram_max_attempts,
                    now=now,
                )
                outcome["failed"] += 1
                logger.warning("Aviso Telegram pendiente: %s", safe_error)
            else:
                self.repository.mark_sent(item["id"], message_id, now=now)
                outcome["sent"] += 1
        return outcome

    def _heartbeat_due(self, now: datetime) -> bool:
        previous = self.repository.last_for_type("WORKER_HEARTBEAT")
        if previous is None:
            return True
        created_at = _as_utc(previous["created_at"])
        return now >= created_at + timedelta(
            minutes=self.settings.telegram_heartbeat_minutes
        )


def _format_cycle_message(result: dict) -> tuple[str, str, str]:
    action = str(result.get("action") or "UNKNOWN")
    symbol = str(result.get("symbol") or "sin símbolo")
    reason = str(result.get("reason") or "").strip()
    if action == "SUBMITTED":
        return (
            f"🟢 MT5 DEMO · COMPRA ABIERTA · {symbol}",
            "\n".join(
                (
                    f"Entrada: {_number(result.get('entry_price'))}",
                    f"Volumen: {_number(result.get('volume'))}",
                    f"Stop loss: {_number(result.get('stop_loss'))}",
                    f"Take profit: {_number(result.get('take_profit'))}",
                    f"Riesgo estimado: {_money(result.get('risk_dollars'))}",
                    "Revise el ticket en MT5 ante cualquier duda.",
                )
            ),
            "high",
        )
    if action in {"LONG_CLOSED", "POSITION_CLOSED_REMOTE"}:
        profit = result.get("realized_profit")
        return (
            f"🔴 MT5 DEMO · COMPRA CERRADA · {symbol}",
            "\n".join(
                (
                    f"Resultado neto registrado por MT5: {_money(profit)}",
                    f"Motivo: {reason or 'cierre confirmado por MT5'}",
                    "Este cierre no abrió una venta en corto.",
                )
            ),
            "high",
        )
    if action == "STOP_RAISED":
        return (
            f"🛡️ MT5 DEMO · STOP ELEVADO · {symbol}",
            (
                f"Nuevo stop: {_number(result.get('stop_loss'))}. "
                f"Avance aproximado: {_number(result.get('profit_r'))}R. "
                "El stop nunca se movió para ampliar la pérdida."
            ),
            "normal",
        )
    if action == "BLOCKED":
        return (
            f"⛔ MT5 DEMO · COMPRA BLOQUEADA · {symbol}",
            reason or "El motor de riesgo no permitió la operación.",
            "normal",
        )
    if action == "DAILY_LIMIT":
        return (
            "⛔ MT5 DEMO · LÍMITE DIARIO",
            reason or "No se permiten nuevas operaciones hoy.",
            "urgent",
        )
    if action == "AUTHORIZATION_EXPIRED":
        return (
            "⏰ MT5 DEMO · AUTORIZACIÓN CADUCADA",
            (
                "El periodo automático de 7 días terminó. El worker continúa "
                "en línea, pero no puede abrir nuevas compras hasta que escriba "
                "nuevamente la frase de activación en la interfaz."
            ),
            "urgent",
        )
    if action == "CONNECTION_RETRY":
        return (
            "🟠 MT5 DEMO · CONEXIÓN INTERRUMPIDA",
            (
                f"{reason or 'MT5 no respondió durante la comprobación previa.'} "
                "No se envió ninguna orden. El worker seguirá intentando "
                "reconectar de forma segura."
            ),
            "urgent",
        )
    if action == "CONNECTION_RECOVERED":
        return (
            "🟢 MT5 DEMO · CONEXIÓN RECUPERADA",
            (
                f"{reason or 'MT5 volvió a responder.'} "
                "La cuenta demo y los controles de riesgo continúan activos."
            ),
            "normal",
        )
    if action == "PREORDER_RETRY":
        return (
            "🟠 MT5 DEMO · REINTENTO PREVIO A ORDEN",
            (
                f"{reason} No se preparó ni envió ninguna orden. Si ocurre "
                "tres veces consecutivas, el worker pedirá ayuda humana."
            ),
            "urgent",
        )
    if action in {"ASSISTANCE_REQUIRED", "ERROR"}:
        return (
            "🚨 MT5 DEMO · AYUDA HUMANA REQUERIDA",
            (
                f"{reason or 'El ciclo terminó con un error seguro'} "
                "Abra MT5, revise posiciones y órdenes. No envíe una orden "
                "manual duplicada."
            ),
            "urgent",
        )
    return ("MT5 DEMO", reason or action, "normal")


def _number(value) -> str:
    if value is None:
        return "consultar MT5"
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return "consultar MT5"


def _money(value) -> str:
    if value is None:
        return "pendiente de conciliación"
    try:
        return f"${float(value):+,.2f}"
    except (TypeError, ValueError):
        return "pendiente de conciliación"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
