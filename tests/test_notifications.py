from datetime import datetime, timedelta, timezone

import pytest

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.exceptions import NotificationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.notifications.service import (
    SignalNotificationService,
    WindowsToastBackend,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


class CapturingBackend:
    def __init__(self):
        self.messages = []

    def send(self, title, body, review_url):
        self.messages.append((title, body, review_url))


def make_signal(timestamp, action=SignalAction.BUY, score=80):
    return TradingSignal(
        symbol="BTCUSD",
        timeframe="15m",
        action=action,
        score=score,
        observed_price=100,
        timestamp=timestamp,
        indicators={"atr": 2},
        reasons_for=["Prueba"],
        reasons_against=[],
        confidence=0.8,
        source="mt5_demo",
    )


@pytest.fixture
def notification_factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def test_notifications_are_disabled_by_default(
    settings, notification_factory
):
    backend = CapturingBackend()
    disabled = settings.notifications.model_copy(update={"enabled": False})
    service = SignalNotificationService(
        notification_factory, disabled, backend
    )
    assert not service.notify_buy_signal(make_signal(datetime.now(timezone.utc)))
    assert backend.messages == []


def test_only_buy_above_threshold_is_notified(
    settings, notification_factory
):
    configured = settings.notifications.model_copy(update={"enabled": True})
    backend = CapturingBackend()
    service = SignalNotificationService(
        notification_factory, configured, backend
    )
    now = datetime.now(timezone.utc)
    assert not service.notify_buy_signal(
        make_signal(now, SignalAction.HOLD), now=now
    )
    assert not service.notify_buy_signal(make_signal(now, score=74), now=now)
    assert service.notify_buy_signal(make_signal(now), now=now)
    assert "127.0.0.1" in backend.messages[0][2]
    assert "alert_symbol=BTCUSD" in backend.messages[0][2]


def test_duplicate_and_cooldown_notifications_are_blocked(
    settings, notification_factory
):
    configured = settings.notifications.model_copy(update={"enabled": True})
    backend = CapturingBackend()
    service = SignalNotificationService(
        notification_factory, configured, backend
    )
    now = datetime.now(timezone.utc)
    first = make_signal(now)
    assert service.notify_buy_signal(first, now=now)
    assert not service.notify_buy_signal(first, now=now)
    assert not service.notify_buy_signal(
        make_signal(now + timedelta(minutes=1)),
        now=now + timedelta(minutes=1),
    )
    assert service.notify_buy_signal(
        make_signal(now + timedelta(minutes=16)),
        now=now + timedelta(minutes=16),
    )
    assert len(backend.messages) == 2


def test_windows_backend_rejects_non_local_review_url():
    with pytest.raises(NotificationError, match="127.0.0.1"):
        WindowsToastBackend().send("test", "test", "https://example.com")
