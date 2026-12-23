from __future__ import annotations

from datetime import datetime, timedelta, timezone

from local_trading_assistant.notifications.telegram import (
    TelegramNotificationService,
)
from local_trading_assistant.security_credentials import TelegramCredentials
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import (
    MobileNotificationRepository,
)


class FakeCredentialStore:
    def __init__(self, token="12345:test-token-value-long-enough", chat_id="99"):
        self.value = TelegramCredentials(token=token, chat_id=chat_id)

    def load(self):
        return self.value

    def save_chat_id(self, chat_id):
        self.value = TelegramCredentials(
            token=self.value.token, chat_id=str(chat_id)
        )


class FakeTransport:
    def __init__(self, fail=False):
        self.fail = fail
        self.messages = []

    def send_message(self, **message):
        self.messages.append(message)
        if self.fail:
            raise RuntimeError("token=12345:test-token-value-long-enough")
        return str(len(self.messages))

    def discover_chat_id(self, **kwargs):
        return "424242"


def factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def configured(settings):
    return settings.notifications.model_copy(
        update={"telegram_enabled": True}
    )


def test_purchase_notification_is_persistent_sent_and_deduplicated(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    result = {
        "action": "SUBMITTED",
        "symbol": "EURUSD",
        "entry_price": 1.1,
        "volume": 0.1,
        "stop_loss": 1.09,
        "take_profit": 1.12,
        "risk_dollars": 12.5,
    }
    first = service.publish_cycle(7, result)
    second = service.publish_cycle(7, result)
    rows = MobileNotificationRepository(session_factory).recent()
    assert first["sent"] == 1
    assert second["sent"] == 0
    assert len(transport.messages) == 1
    assert rows[0]["status"] == "SENT"
    assert rows[0]["event_key"] == "mt5-cycle:7"
    assert "COMPRA ABIERTA" in rows[0]["title"]
    assert "12.50" in rows[0]["body"]


def test_close_notification_reports_net_result_and_never_opens_short(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    service.publish_cycle(
        8,
        {
            "action": "POSITION_CLOSED_REMOTE",
            "symbol": "EURUSD",
            "realized_profit": 25.75,
            "reason": "Take profit confirmado.",
        },
    )
    text = transport.messages[0]["body"]
    assert "$+25.75" in text
    assert "no abrió una venta en corto" in text


def test_failed_delivery_is_redacted_and_retried_later(settings):
    session_factory = factory()
    transport = FakeTransport(fail=True)
    now = datetime.now(timezone.utc)
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    outcome = service.publish_cycle(
        9,
        {"action": "ERROR", "reason": "Conexión interrumpida."},
        now=now,
    )
    row = MobileNotificationRepository(session_factory).recent()[0]
    assert outcome["failed"] == 1
    assert row["status"] == "PENDING"
    assert row["attempts"] == 1
    assert "test-token" not in row["last_error"]
    assert row["next_attempt_at"] > now.replace(tzinfo=None)


def test_heartbeat_is_not_repeated_before_configured_interval(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    now = datetime.now(timezone.utc)
    service.publish_cycle(10, {"action": "HOLD"}, now=now)
    service.publish_cycle(
        11, {"action": "HOLD"}, now=now + timedelta(minutes=10)
    )
    assert len(transport.messages) == 1
    assert "BOT EN LÍNEA" in transport.messages[0]["title"]


def test_expiration_notification_is_sent_only_once_per_authorization(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    result = {
        "action": "AUTHORIZATION_EXPIRED",
        "authorization_id": "2026-07-27T00:00:00+00:00",
        "reason": "El desbloqueo automático MT5 demo caducó.",
    }
    service.publish_cycle(20, result)
    service.publish_cycle(21, result)
    rows = MobileNotificationRepository(session_factory).recent()
    assert len(transport.messages) == 1
    assert len(rows) == 1
    assert rows[0]["event_key"].startswith("mt5-authorization-expired:")
    assert "AUTORIZACIÓN CADUCADA" in rows[0]["title"]


def test_connection_outage_notifies_once_and_recovery_notifies(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    outage = {
        "action": "CONNECTION_RETRY",
        "outage_id": "outage-1",
        "reason": "IPC timeout antes de enviar.",
    }
    service.publish_cycle(30, outage)
    service.publish_cycle(31, outage)
    service.publish_cycle(
        32,
        {
            "action": "CONNECTION_RECOVERED",
            "outage_id": "outage-1",
            "reason": "Cuenta demo verificada.",
        },
    )
    assert len(transport.messages) == 2
    rows = MobileNotificationRepository(session_factory).recent()
    assert {row["event_type"] for row in rows} == {
        "CONNECTION_RETRY",
        "CONNECTION_RECOVERED",
    }


def test_chat_is_detected_and_saved_without_persisting_token(settings):
    session_factory = factory()
    store = FakeCredentialStore(chat_id=None)
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=store,
        transport=FakeTransport(),
    )
    assert service.discover_and_save_chat() == "424242"
    assert store.load().chat_id == "424242"
    rows = MobileNotificationRepository(session_factory).recent()
    assert rows == []


def test_funnel_sends_m15_coverage_and_daily_report_once(settings):
    session_factory = factory()
    transport = FakeTransport()
    service = TelegramNotificationService(
        session_factory,
        configured(settings),
        credential_store=FakeCredentialStore(),
        transport=transport,
    )
    now = datetime(2026, 7, 31, 23, 0, tzinfo=timezone.utc)
    funnel = {
        "enabled": True,
        "new_m15_symbols": ["EURUSD"],
        "low_coverage": True,
        "live_markets": 2,
        "total_markets": 17,
        "unique_opportunities": 12,
        "reached": {
            "M15_CONFIRMED": 2,
            "M5_TRIGGERED": 1,
            "ORDER_SUBMITTED": 0,
        },
        "blocked_by": {"M5_TRIGGER": 2},
    }

    service.publish_funnel(
        100,
        funnel,
        timezone_name="America/Guatemala",
        report_hour=16,
        now=now,
    )
    service.publish_funnel(
        100,
        funnel,
        timezone_name="America/Guatemala",
        report_hour=16,
        now=now + timedelta(minutes=5),
    )

    rows = MobileNotificationRepository(session_factory).recent()
    assert len(rows) == 3
    assert len(transport.messages) == 3
    assert {row["event_type"] for row in rows} == {
        "M15_WAITING_M5",
        "LOW_MARKET_COVERAGE",
        "DAILY_FUNNEL_REPORT",
    }
