from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.bearish_shadow import (
    Mt5BearishShadowEvaluationService,
)
from local_trading_assistant.analysis.models import (
    MarketRegime,
    ProfessionalAnalysis,
)
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5BearishShadowOpportunityRepository,
)


@pytest.fixture
def bearish_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_bearish_shadow_uses_future_bars_and_never_enables_shorts(
    settings, bearish_factory
):
    timestamp = datetime(2026, 7, 30, 12, 0, tzinfo=timezone.utc)
    service = Mt5BearishShadowEvaluationService(
        bearish_factory, settings
    )
    analysis = _analysis(timestamp, SignalAction.HOLD)
    service.process(
        SimpleNamespace(
            analyses=[analysis],
            candles={"EURUSD": _candles(timestamp, [])},
        )
    )
    result = service.process(
        SimpleNamespace(
            analyses=[analysis],
            candles={
                "EURUSD": _candles(
                    timestamp, [99, 98, 97, 96, 1]
                )
            },
        )
    )
    row = Mt5BearishShadowOpportunityRepository(
        bearish_factory
    ).recent(1)[0]

    assert result["short_orders_enabled"] is False
    assert result["observational_only"] is True
    assert row["exit_price"] == 96
    assert row["gross_return"] == pytest.approx(0.04)
    assert row["net_return"] == pytest.approx(0.0396)
    assert row["maximum_favorable_excursion"] == pytest.approx(0.045)
    assert row["maximum_adverse_excursion"] == pytest.approx(0.005)


def test_bearish_shadow_excludes_buy_signals(settings, bearish_factory):
    timestamp = datetime(2026, 7, 30, 12, 0, tzinfo=timezone.utc)
    result = Mt5BearishShadowEvaluationService(
        bearish_factory, settings
    ).process(
        SimpleNamespace(
            analyses=[_analysis(timestamp, SignalAction.BUY)],
            candles={"EURUSD": _candles(timestamp, [])},
        )
    )
    assert result["recorded_this_cycle"] == 0
    assert result["pending"] == 0


def _analysis(timestamp: datetime, action: SignalAction):
    return ProfessionalAnalysis(
        symbol="EURUSD",
        category="forex",
        timeframe="15m",
        timestamp=timestamp,
        price=100,
        action=action,
        bullish_score=75 if action == SignalAction.BUY else 20,
        bearish_score=75,
        quality_score=90,
        confidence=0.8,
        regime=MarketRegime.TREND_DOWN,
        statistics={},
        indicators={},
        reasons=["Sesgo bajista"],
        warnings=[],
        execution_eligible=action == SignalAction.BUY,
    )


def _candles(timestamp: datetime, closes: list[float]):
    values = [100, *closes]
    return pd.DataFrame(
        {
            "timestamp": [
                timestamp + timedelta(minutes=15 * index)
                for index in range(len(values))
            ],
            "open": [value + 0.2 for value in values],
            "high": [value + 0.5 for value in values],
            "low": [value - 0.5 for value in values],
            "close": values,
            "volume": [100] * len(values),
        }
    )
