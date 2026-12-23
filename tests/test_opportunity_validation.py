from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.opportunity_validation import (
    Mt5OpportunityValidationService,
)
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5OpportunityValidationSnapshotRepository,
    Mt5ShadowOpportunityRepository,
)


def test_phase29_uses_strict_chronology_and_validates_cost_resistant_group(
    settings,
):
    factory = _factory()
    repository = Mt5ShadowOpportunityRepository(factory)
    start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)
    for index in range(60):
        timestamp = start + timedelta(days=index)
        _resolved(
            repository,
            key=f"strong-{index}",
            timestamp=timestamp,
            symbol="US500",
            gross_return=0.0012,
        )
        _resolved(
            repository,
            key=f"weak-{index}",
            timestamp=timestamp,
            symbol="NAS100.fs",
            gross_return=0.0005,
        )
        _resolved(
            repository,
            key=f"negative-{index}",
            timestamp=timestamp,
            symbol="XAUUSD",
            gross_return=-0.0003,
        )

    result = Mt5OpportunityValidationService(factory, settings).build(
        now=datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)
    )

    assert result["source_samples"] == 180
    assert result["chronological_split"] is True
    assert result["future_information_used"] is False
    assert result["execution_filters_changed"] is False
    assert result["automatic_apply_filters"] is False
    split = result["split"]
    assert split["development"]["end"] < split["validation"]["start"]
    assert split["validation"]["end"] < split["out_of_sample"]["start"]
    strong = _combination(result, "US500")
    weak = _combination(result, "NAS100.fs")
    negative = _combination(result, "XAUUSD")
    assert strong["status"] == "VALIDATED_OUT_OF_SAMPLE"
    assert strong["out_of_sample_stress"]["adverse"][
        "average_net_return"
    ] > 0
    assert strong["walk_forward"]["pass_rate"] == 1
    assert weak["status"] == "PROMISING"
    assert weak["out_of_sample"]["average_net_return"] > 0
    assert weak["out_of_sample_stress"]["adverse"][
        "average_net_return"
    ] < 0
    assert negative["status"] == "REJECTED"


def test_phase29_marks_small_groups_insufficient(settings):
    factory = _factory()
    repository = Mt5ShadowOpportunityRepository(factory)
    start = datetime(2026, 7, 1, 14, 0, tzinfo=timezone.utc)
    for index in range(29):
        _resolved(
            repository,
            key=f"small-{index}",
            timestamp=start + timedelta(days=index),
            symbol="EURUSD",
            gross_return=0.01,
        )

    result = Mt5OpportunityValidationService(factory, settings).build(
        now=datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)
    )

    assert _combination(result, "EURUSD")["status"] == "INSUFFICIENT"
    assert result["overall_status"] == "INSUFFICIENT"


def test_phase29_snapshot_is_cached_and_does_not_repeat_full_analysis(settings):
    factory = _factory()
    repository = Mt5ShadowOpportunityRepository(factory)
    snapshots = Mt5OpportunityValidationSnapshotRepository(factory)
    start = datetime(2026, 7, 1, 8, 0, tzinfo=timezone.utc)
    for index in range(30):
        _resolved(
            repository,
            key=f"initial-{index}",
            timestamp=start + timedelta(days=index),
            symbol="US500",
            gross_return=0.0012,
        )
    service = Mt5OpportunityValidationService(factory, settings)
    now = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)

    first = service.refresh(now=now)
    _resolved(
        repository,
        key="added-after-snapshot",
        timestamp=start + timedelta(days=31),
        symbol="US500",
        gross_return=0.0012,
    )
    cached = service.refresh(now=now + timedelta(minutes=1))
    refreshed = service.refresh(now=now + timedelta(minutes=16))

    assert first["cached"] is False
    assert first["source_samples"] == 30
    assert cached["cached"] is True
    assert cached["source_samples"] == 30
    assert refreshed["cached"] is False
    assert refreshed["source_samples"] == 31
    latest = snapshots.latest()
    assert latest is not None
    assert latest["source_samples"] == 31
    assert latest["payload"]["automatic_apply_filters"] is False


def _combination(result: dict, symbol: str) -> dict:
    return next(
        item for item in result["combinations"] if item["symbol"] == symbol
    )


def _factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _resolved(
    repository,
    *,
    key: str,
    timestamp: datetime,
    symbol: str,
    gross_return: float,
) -> None:
    cost = 0.0004
    repository.add_if_missing(
        {
            "shadow_key": key,
            "symbol": symbol,
            "timeframe": "15m",
            "signal_timestamp": timestamp,
            "entry_price": 100,
            "bullish_score": 65,
            "bearish_score": 20,
            "quality_score": 100,
            "regime": "TREND_UP",
            "blockers": ["M5 no activó la entrada."],
            "horizon_bars": 4,
            "estimated_cost_rate": cost,
            "status": "PENDING",
            "created_at": timestamp,
        }
    )
    repository.resolve(
        key,
        exit_timestamp=timestamp + timedelta(hours=1),
        exit_price=100 * (1 + gross_return),
        gross_return=gross_return,
        net_return=gross_return - cost,
        maximum_favorable_excursion=max(gross_return, 0) + 0.001,
        maximum_adverse_excursion=min(gross_return, 0) - 0.001,
        resolved_at=timestamp + timedelta(hours=1),
    )
