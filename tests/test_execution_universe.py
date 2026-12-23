from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.mt5.execution_universe import (
    Mt5ExecutionUniverseService,
)
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


@pytest.fixture
def universe_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_universe_prioritizes_affordable_positive_evidence(
    settings, universe_factory
):
    repository = Mt5ShadowOpportunityRepository(universe_factory)
    timestamp = datetime(2026, 7, 30, 12, 0, tzinfo=timezone.utc)
    for index in range(30):
        key = f"US500|15m|{index}"
        repository.add_if_missing(
            {
                "shadow_key": key,
                "symbol": "US500",
                "timeframe": "15m",
                "signal_timestamp": timestamp + timedelta(minutes=index),
                "entry_price": 100,
                "bullish_score": 65,
                "bearish_score": 20,
                "quality_score": 90,
                "regime": "TREND_UP",
                "blockers": ["M5"],
                "horizon_bars": 4,
                "estimated_cost_rate": 0.0004,
                "status": "PENDING",
                "created_at": timestamp,
            }
        )
        repository.resolve(
            key,
            exit_timestamp=timestamp + timedelta(hours=1),
            exit_price=101,
            gross_return=0.01,
            net_return=0.005,
            maximum_favorable_excursion=0.01,
            maximum_adverse_excursion=-0.002,
            resolved_at=timestamp + timedelta(hours=1),
        )
    report = SimpleNamespace(
        analyses=[
            SimpleNamespace(symbol="EURUSD", category="forex"),
            SimpleNamespace(symbol="US500", category="indices"),
            SimpleNamespace(symbol="XAUUSD", category="metales"),
        ]
    )
    capital = {
        "EURUSD": _capital(True, 100, 750),
        "US500": _capital(True, 50, 750),
        "XAUUSD": _capital(False, 4000, 750),
    }

    result = Mt5ExecutionUniverseService(
        universe_factory, settings
    ).build(report, capital)

    assert result["rows"][0]["symbol"] == "US500"
    assert result["rows"][0]["status"] == "VERIFIED_POSITIVE"
    assert result["priority_by_symbol"]["US500"] == 4
    assert result["priority_by_symbol"]["EURUSD"] == 2
    assert result["priority_by_symbol"]["XAUUSD"] == 0
    assert result["negative_evidence_blocks_orders"] is False


def _capital(affordable: bool, minimum: float, maximum: float):
    return SimpleNamespace(
        affordable=affordable,
        minimum_notional=minimum,
        maximum_notional=maximum,
    )
