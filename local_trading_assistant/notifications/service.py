from __future__ import annotations

import hashlib
import importlib
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import NotificationSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import NotificationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.storage.models import NotificationEventRecord


class NotificationBackend(Protocol):
    def send(self, title: str, body: str, review_url: str) -> None: ...


class WindowsToastBackend:
    def send(self, title: str, body: str, review_url: str) -> None:
        _validate_local_url(review_url)
        try:
            notifier = importlib.import_module("win11toast")
            notifier.notify(
                title,
                body,
                on_click=review_url,
                button={
                    "activationType": "protocol",
                    "arguments": review_url,
                    "content": "Revisar compra",
                },
                duration="long",
            )
        except ImportError as exc:
            raise NotificationError(
                "Instale win11toast para mostrar avisos nativos de Windows."
            ) from exc
        except Exception as exc:
            raise NotificationError(
                "Windows no pudo mostrar la notificación."
            ) from exc


class SignalNotificationService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: NotificationSettings,
        backend: NotificationBackend,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.backend = backend

    def notify_buy_signal(
        self, signal: TradingSignal, now: datetime | None = None
    ) -> bool:
        now = now or datetime.now(timezone.utc)
        if not self.settings.enabled:
            return False
        if signal.action != SignalAction.BUY:
            return False
        if signal.score < self.settings.minimum_buy_score:
            return False
        fingerprint = _fingerprint(signal)
        with self.session_factory() as session:
            if session.scalar(
                select(NotificationEventRecord).where(
                    NotificationEventRecord.fingerprint == fingerprint
                )
            ):
                return False
            latest = session.scalar(
                select(NotificationEventRecord)
                .where(NotificationEventRecord.symbol == signal.symbol)
                .order_by(NotificationEventRecord.notified_at.desc())
                .limit(1)
            )
            if latest and now < _as_utc(latest.notified_at) + timedelta(
                minutes=self.settings.cooldown_minutes
            ):
                return False

        review_url = _review_url(self.settings.review_url, signal)
        self.backend.send(
            f"Posible compra · {signal.symbol}",
            (
                f"Puntuación {signal.score:.0f}/100 · "
                f"Precio {signal.observed_price:.8g}. "
                "Revise riesgo, stop y vigencia antes de confirmar."
            ),
            review_url,
        )
        with self.session_factory.begin() as session:
            session.add(
                NotificationEventRecord(
                    fingerprint=fingerprint,
                    symbol=signal.symbol,
                    timeframe=signal.timeframe,
                    action=signal.action.value,
                    score=signal.score,
                    observed_price=signal.observed_price,
                    review_url=review_url,
                    signal_timestamp=signal.timestamp,
                    notified_at=now,
                )
            )
        return True


def _fingerprint(signal: TradingSignal) -> str:
    raw = "|".join(
        (
            signal.symbol,
            signal.timeframe,
            signal.action.value,
            signal.timestamp.astimezone(timezone.utc).isoformat(),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _review_url(base_url: str, signal: TradingSignal) -> str:
    _validate_local_url(base_url)
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query))
    query.update(
        {
            "alert_symbol": signal.symbol,
            "alert_timeframe": signal.timeframe,
            "alert_at": signal.timestamp.astimezone(timezone.utc).isoformat(),
        }
    )
    return urlunparse(parsed._replace(query=urlencode(query)))


def _validate_local_url(value: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
        raise NotificationError(
            "El botón de la notificación solo puede abrir 127.0.0.1."
        )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
