from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.models import (
    MarketRegime,
    MultiTimeframeContext,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.staged_setup import (
    Mt5StagedLongSetupService,
)
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5StagedLongSetupRepository,
)


@pytest.fixture
def staged_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_m15_arms_then_later_m5_restores_buy(
    settings, staged_factory
):
    confirmation = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5StagedLongSetupService(staged_factory, settings)
    armed_report = _report(
        _analysis(
            confirmation,
            m15=True,
            m5=False,
            score=70,
        )
    )

    armed = service.process(
        armed_report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=16),
    )
    assert armed["armed_this_cycle"] == 1
    assert armed["triggered_this_cycle"] == 0
    assert armed_report.analyses[0].action == SignalAction.HOLD

    trigger_report = _report(
        _analysis(
            confirmation + timedelta(minutes=15),
            m15=False,
            m5=True,
            score=70,
            m5_timestamp=confirmation + timedelta(minutes=25),
        )
    )
    triggered = service.process(
        trigger_report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=31),
    )

    assert triggered["triggered_this_cycle"] == 1
    assert triggered["triggered_symbols"] == ["EURUSD"]
    assert trigger_report.analyses[0].action == SignalAction.BUY
    assert trigger_report.analyses[0].execution_eligible is True
    assert "Setup secuencial aprobado" in (
        trigger_report.analyses[0].reasons[-1]
    )
    assert not any(
        warning.startswith("Compra bloqueada: la secuencia")
        for warning in trigger_report.analyses[0].warnings
    )
    row = Mt5StagedLongSetupRepository(staged_factory).recent(1)[0]
    assert row["status"] == "TRIGGERED"
    assert row["trigger_timestamp"] == (
        confirmation + timedelta(minutes=25)
    ).replace(tzinfo=None)


def test_setup_does_not_trigger_below_existing_score_threshold(
    settings, staged_factory
):
    confirmation = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5StagedLongSetupService(staged_factory, settings)
    service.process(
        _report(_analysis(confirmation, m15=True, m5=False, score=65)),
        allow_trigger=True,
        now=confirmation + timedelta(minutes=16),
    )
    report = _report(
        _analysis(
            confirmation + timedelta(minutes=15),
            m15=False,
            m5=True,
            score=65,
        )
    )

    result = service.process(
        report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=31),
    )

    assert result["triggered_this_cycle"] == 0
    assert result["armed"] == 1
    assert report.analyses[0].action == SignalAction.HOLD


def test_setup_is_cancelled_when_higher_context_turns_bearish(
    settings, staged_factory
):
    confirmation = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5StagedLongSetupService(staged_factory, settings)
    service.process(
        _report(_analysis(confirmation, m15=True, m5=False)),
        allow_trigger=True,
        now=confirmation + timedelta(minutes=16),
    )
    report = _report(
        _analysis(
            confirmation + timedelta(minutes=15),
            m15=False,
            m5=True,
            higher_bias="BEARISH",
        )
    )

    result = service.process(
        report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=31),
    )

    assert result["cancelled_this_cycle"] == 1
    assert result["triggered_this_cycle"] == 0
    assert report.analyses[0].action == SignalAction.HOLD
    assert Mt5StagedLongSetupRepository(
        staged_factory
    ).recent(1)[0]["status"] == "CANCELLED"


def test_expired_setup_cannot_trigger_or_rearm_same_confirmation(
    settings, staged_factory
):
    confirmation = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5StagedLongSetupService(staged_factory, settings)
    service.process(
        _report(_analysis(confirmation, m15=True, m5=False)),
        allow_trigger=True,
        now=confirmation + timedelta(minutes=16),
    )
    report = _report(
        _analysis(
            confirmation,
            m15=True,
            m5=True,
            score=80,
            m5_timestamp=confirmation + timedelta(minutes=65),
        )
    )

    result = service.process(
        report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=66),
    )

    assert result["expired_this_cycle"] == 1
    assert result["armed_this_cycle"] == 0
    assert result["triggered_this_cycle"] == 0
    assert report.analyses[0].action == SignalAction.HOLD


def test_open_position_or_sell_bias_cannot_trigger_setup(
    settings, staged_factory
):
    confirmation = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5StagedLongSetupService(staged_factory, settings)
    report = _report(
        _analysis(
            confirmation,
            m15=True,
            m5=True,
            score=80,
        )
    )
    blocked = service.process(
        report,
        allow_trigger=False,
        now=confirmation + timedelta(minutes=16),
    )
    assert blocked["armed_this_cycle"] == 1
    assert blocked["triggered_this_cycle"] == 0

    sell_report = _report(
        _analysis(
            confirmation + timedelta(minutes=15),
            m15=False,
            m5=True,
            score=80,
            action=SignalAction.SELL,
        )
    )
    result = service.process(
        sell_report,
        allow_trigger=True,
        now=confirmation + timedelta(minutes=31),
    )
    assert result["triggered_this_cycle"] == 0
    assert sell_report.analyses[0].action == SignalAction.SELL


def _report(analysis):
    return SimpleNamespace(analyses=[analysis])


def _analysis(
    timestamp: datetime,
    *,
    m15: bool,
    m5: bool,
    score: float = 75,
    higher_bias: str = "BULLISH",
    action: SignalAction = SignalAction.HOLD,
    m5_timestamp: datetime | None = None,
) -> ProfessionalAnalysis:
    context = MultiTimeframeContext(
        zone_bias="DEMAND",
        higher_timeframe_bias=higher_bias,
        hourly_structure="BULLISH",
        fifteen_minute_confirmation=m15,
        five_minute_entry=m5,
        long_ready=m15 and m5 and higher_bias != "BEARISH",
        daily_support=90,
        daily_resistance=110,
        four_hour_support=95,
        four_hour_resistance=108,
        fifteen_minute_timestamp=timestamp,
        five_minute_timestamp=m5_timestamp or timestamp,
    )
    return ProfessionalAnalysis(
        symbol="EURUSD",
        category="forex",
        timeframe="15m",
        timestamp=timestamp,
        price=100,
        action=action,
        bullish_score=score,
        bearish_score=10,
        quality_score=100,
        confidence=0.7,
        regime=MarketRegime.TREND_UP,
        statistics={},
        indicators={},
        reasons=["Tendencia alcista"],
        warnings=[
            "Compra bloqueada: la secuencia D1/H4 → H1 → M15 → M5 aún no está alineada.",
            "M15 todavía no confirmó una ruptura alcista.",
        ],
        execution_eligible=False,
        multi_timeframe=context,
    )
