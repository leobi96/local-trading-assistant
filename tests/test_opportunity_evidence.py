from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from local_trading_assistant.analysis.opportunity_evidence import (
    Mt5OpportunityEvidenceService,
)
from local_trading_assistant.storage.models import Base
from local_trading_assistant.storage.repositories import (
    Mt5ShadowOpportunityRepository,
)


def test_evidence_groups_only_resolved_outcomes_and_never_changes_execution(
    settings,
):
    factory = _factory()
    repository = Mt5ShadowOpportunityRepository(factory)
    now = datetime(2026, 7, 31, 18, 0, tzinfo=timezone.utc)
    for index in range(20):
        positive = index < 10
        timestamp = datetime(
            2026,
            7,
            30,
            8 if positive else 14,
            index,
            tzinfo=timezone.utc,
        )
        blockers = (
            ["M5 no activó la entrada."]
            if positive
            else ["El lote mínimo no cabe en el capital permitido."]
        )
        _add(
            repository,
            key=f"resolved-{index}",
            timestamp=timestamp,
            symbol="EURUSD" if positive else "XAUUSD",
            blockers=blockers,
            net_return=0.01 if positive else -0.005,
            resolved=True,
        )
    _add(
        repository,
        key="pending",
        timestamp=now - timedelta(hours=1),
        symbol="BTCUSD",
        blockers=["M15 no confirmó la ruptura."],
        net_return=0.50,
        resolved=False,
    )
    configured = settings.model_copy(
        update={
            "mt5_opportunity_evidence": (
                settings.mt5_opportunity_evidence.model_copy(
                    update={
                        "minimum_total_samples": 20,
                        "minimum_group_samples": 10,
                    }
                )
            )
        }
    )

    result = Mt5OpportunityEvidenceService(factory, configured).build(now=now)

    assert result["overall"]["samples"] == 20
    assert result["calibration_review_ready"] is True
    assert result["costs_included"] is True
    assert result["future_information_used"] is False
    assert result["execution_filters_changed"] is False
    assert result["automatic_calibration_enabled"] is False
    assert {row["group"] for row in result["by_symbol"]} == {
        "EURUSD",
        "XAUUSD",
    }
    sessions = {row["group"] for row in result["by_session"]}
    assert sessions == {"LONDON", "LONDON_NEW_YORK_OVERLAP"}
    blockers = {row["group"] for row in result["by_primary_blocker"]}
    assert blockers == {"M5_TRIGGER", "CAPITAL"}
    eurusd = next(
        row for row in result["by_symbol"] if row["group"] == "EURUSD"
    )
    assert eurusd["evidence_status"] == "POSITIVE_TENDENCY"
    assert eurusd["minimum_sample_reached"] is True
    assert 0 <= eurusd["favorable_rate_low"] <= 1
    assert 0 <= eurusd["favorable_rate_high"] <= 1


def test_evidence_respects_lookback_and_minimum_sample_barrier(settings):
    factory = _factory()
    repository = Mt5ShadowOpportunityRepository(factory)
    now = datetime(2026, 7, 31, 18, 0, tzinfo=timezone.utc)
    _add(
        repository,
        key="recent",
        timestamp=now - timedelta(days=1),
        symbol="EURUSD",
        blockers=["La estructura H1 es BEARISH."],
        net_return=0.01,
        resolved=True,
    )
    _add(
        repository,
        key="old",
        timestamp=now - timedelta(days=100),
        symbol="EURUSD",
        blockers=["La estructura H1 es BEARISH."],
        net_return=0.50,
        resolved=True,
    )

    result = Mt5OpportunityEvidenceService(factory, settings).build(now=now)

    assert result["overall"]["samples"] == 1
    assert result["overall"]["average_net_return"] == 0.01
    assert result["overall"]["evidence_status"] == "INSUFFICIENT"
    assert result["calibration_review_ready"] is False


def _factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _add(
    repository,
    *,
    key: str,
    timestamp: datetime,
    symbol: str,
    blockers: list[str],
    net_return: float,
    resolved: bool,
) -> None:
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
            "blockers": blockers,
            "horizon_bars": 4,
            "estimated_cost_rate": 0.0004,
            "status": "PENDING",
            "created_at": timestamp,
        }
    )
    if resolved:
        repository.resolve(
            key,
            exit_timestamp=timestamp + timedelta(hours=1),
            exit_price=100 * (1 + net_return + 0.0004),
            gross_return=net_return + 0.0004,
            net_return=net_return,
            maximum_favorable_excursion=max(net_return, 0) + 0.002,
            maximum_adverse_excursion=min(net_return, 0) - 0.002,
            resolved_at=timestamp + timedelta(hours=1),
        )
