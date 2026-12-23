from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.models import (
    MarketRegime,
    MultiTimeframeContext,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.shadow_evaluation import (
    Mt5ShadowEvaluationService,
)
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


@pytest.fixture
def shadow_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_shadow_candidate_is_deduplicated_and_waits_for_complete_horizon(
    settings, shadow_factory
):
    timestamp = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    analysis = _analysis(timestamp, action=SignalAction.HOLD)
    service = Mt5ShadowEvaluationService(shadow_factory, settings)
    report = SimpleNamespace(
        analyses=[analysis],
        candles={"EURUSD": _candles(timestamp, future_closes=[])},
    )

    first = service.process(
        report,
        capital_eligibility={"EURUSD": SimpleNamespace(affordable=True)},
        now=timestamp + timedelta(minutes=1),
    )
    duplicate = service.process(
        report,
        capital_eligibility={"EURUSD": SimpleNamespace(affordable=True)},
        now=timestamp + timedelta(minutes=2),
    )

    assert first["recorded_this_cycle"] == 1
    assert first["pending"] == 1
    assert duplicate["recorded_this_cycle"] == 0
    assert duplicate["pending"] == 1
    assert duplicate["resolved"] == 0


def test_shadow_outcome_uses_only_future_closed_bars_and_subtracts_costs(
    settings, shadow_factory
):
    timestamp = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    service = Mt5ShadowEvaluationService(shadow_factory, settings)
    analysis = _analysis(timestamp, action=SignalAction.HOLD)
    initial = SimpleNamespace(
        analyses=[analysis],
        candles={"EURUSD": _candles(timestamp, future_closes=[])},
    )
    service.process(initial, now=timestamp + timedelta(minutes=1))

    incomplete = SimpleNamespace(
        analyses=[analysis],
        candles={
            "EURUSD": _candles(
                timestamp,
                future_closes=[101, 102, 103],
            )
        },
    )
    waiting = service.process(
        incomplete, now=timestamp + timedelta(minutes=46)
    )
    assert waiting["resolved"] == 0
    assert waiting["pending"] == 1

    complete = SimpleNamespace(
        analyses=[analysis],
        candles={
            "EURUSD": _candles(
                timestamp,
                future_closes=[101, 102, 103, 104, 500],
            )
        },
    )
    resolved = service.process(
        complete, now=timestamp + timedelta(minutes=76)
    )
    row = Mt5ShadowOpportunityRepository(shadow_factory).recent(1)[0]

    assert resolved["resolved_this_cycle"] == 1
    assert resolved["pending"] == 0
    assert resolved["favorable"] == 1
    assert row["exit_price"] == 104
    assert row["gross_return"] == pytest.approx(0.04)
    assert row["net_return"] == pytest.approx(0.0396)
    assert row["maximum_favorable_excursion"] == pytest.approx(0.045)
    assert row["maximum_adverse_excursion"] == pytest.approx(0.005)


def test_executable_buy_is_not_mislabeled_as_shadow_rejection(
    settings, shadow_factory
):
    timestamp = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    analysis = _analysis(
        timestamp,
        action=SignalAction.BUY,
        long_ready=True,
    )
    report = SimpleNamespace(
        analyses=[analysis],
        candles={"EURUSD": _candles(timestamp, future_closes=[])},
    )

    result = Mt5ShadowEvaluationService(
        shadow_factory, settings
    ).process(
        report,
        capital_eligibility={"EURUSD": SimpleNamespace(affordable=True)},
    )

    assert result["recorded_this_cycle"] == 0
    assert result["pending"] == 0


def test_capital_blocked_buy_is_measured_without_changing_its_action(
    settings, shadow_factory
):
    timestamp = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    analysis = _analysis(
        timestamp,
        action=SignalAction.BUY,
        long_ready=True,
    )
    report = SimpleNamespace(
        analyses=[analysis],
        candles={"EURUSD": _candles(timestamp, future_closes=[])},
    )

    result = Mt5ShadowEvaluationService(
        shadow_factory, settings
    ).process(
        report,
        capital_eligibility={"EURUSD": SimpleNamespace(affordable=False)},
    )
    row = Mt5ShadowOpportunityRepository(shadow_factory).recent(1)[0]

    assert result["recorded_this_cycle"] == 1
    assert analysis.action == SignalAction.BUY
    assert "capital permitido" in row["blockers"][0]


def _analysis(
    timestamp: datetime,
    *,
    action: SignalAction,
    long_ready: bool = False,
) -> ProfessionalAnalysis:
    context = MultiTimeframeContext(
        zone_bias="DEMAND",
        higher_timeframe_bias="BULLISH",
        hourly_structure="BULLISH",
        fifteen_minute_confirmation=long_ready,
        five_minute_entry=long_ready,
        long_ready=long_ready,
        daily_support=90,
        daily_resistance=110,
        four_hour_support=95,
        four_hour_resistance=108,
    )
    return ProfessionalAnalysis(
        symbol="EURUSD",
        category="forex",
        timeframe="15m",
        timestamp=timestamp,
        price=100,
        action=action,
        bullish_score=65 if action == SignalAction.HOLD else 75,
        bearish_score=20,
        quality_score=100,
        confidence=0.65,
        regime=MarketRegime.TREND_UP,
        statistics={},
        indicators={},
        reasons=["Tendencia alcista"],
        warnings=[],
        execution_eligible=action == SignalAction.BUY and long_ready,
        multi_timeframe=context,
    )


def _candles(
    timestamp: datetime,
    *,
    future_closes: list[float],
) -> pd.DataFrame:
    timestamps = [timestamp] + [
        timestamp + timedelta(minutes=15 * (index + 1))
        for index in range(len(future_closes))
    ]
    closes = [100, *future_closes]
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": [price - 0.2 for price in closes],
            "high": [price + 0.5 for price in closes],
            "low": [price - 0.5 for price in closes],
            "close": closes,
            "volume": [100] * len(closes),
            "symbol": ["EURUSD"] * len(closes),
            "timeframe": ["15m"] * len(closes),
        }
    )
