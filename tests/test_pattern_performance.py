from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from local_trading_assistant.analysis.models import PatternPerformanceEvidence
from local_trading_assistant.analysis.pattern_performance import (
    PatternEvidenceStatus,
    evaluate_pattern_performance,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import (
    PatternPerformanceRepository,
)


def _repeated_marubozu_frame() -> pd.DataFrame:
    count = 180
    close = np.linspace(100, 118, count)
    open_ = close - 0.05
    high = close + 0.20
    low = open_ - 0.20
    volume = np.full(count, 100.0)
    for index in range(65, count - 6, 12):
        open_[index] = close[index] - 1.0
        high[index] = close[index] + 0.02
        low[index] = open_[index] - 0.02
        volume[index] = 150
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(
                end=datetime.now(timezone.utc), periods=count, freq="15min"
            ),
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "symbol": "EURUSD",
            "timeframe": "15m",
        }
    )


def _professional_with(settings, **updates):
    performance = settings.professional.pattern_performance.model_copy(
        update=updates
    )
    return settings.professional.model_copy(
        update={"pattern_performance": performance}
    )


def test_performance_uses_only_events_with_complete_future(settings):
    frame = _repeated_marubozu_frame()
    frame.loc[
        frame.index[-1], ["open", "high", "low", "close", "volume"]
    ] = [117, 118.02, 116.98, 118, 150]
    results = evaluate_pattern_performance(
        frame,
        settings.strategy.indicators,
        settings.professional,
    )
    marubozu = [
        item for item in results if item.pattern_code == "bullish_marubozu"
    ]
    assert marubozu
    assert sum(item.samples for item in marubozu) == 10


def test_costs_are_subtracted_from_every_historical_outcome(settings):
    frame = _repeated_marubozu_frame()
    free = evaluate_pattern_performance(
        frame,
        settings.strategy.indicators,
        _professional_with(
            settings,
            estimated_round_trip_cost_rate=0,
            minimum_samples=2,
        ),
    )
    costly = evaluate_pattern_performance(
        frame,
        settings.strategy.indicators,
        _professional_with(
            settings,
            estimated_round_trip_cost_rate=0.01,
            minimum_samples=2,
        ),
    )
    free_map = {item.evidence_key: item for item in free}
    costly_map = {item.evidence_key: item for item in costly}
    key = next(
        key for key in free_map if key[0] == "bullish_marubozu"
    )
    assert key in costly_map
    assert (
        free_map[key].average_net_return
        - costly_map[key].average_net_return
    ) == pytest.approx(0.01)


def test_minimum_sample_marks_evidence_as_insufficient(settings):
    results = evaluate_pattern_performance(
        _repeated_marubozu_frame(),
        settings.strategy.indicators,
        _professional_with(settings, minimum_samples=100),
    )
    assert results
    assert all(
        item.status == PatternEvidenceStatus.INSUFFICIENT for item in results
    )


def test_pattern_performance_repository_upserts_latest_evidence():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    repository = PatternPerformanceRepository(create_session_factory(engine))
    evidence = PatternPerformanceEvidence(
        pattern_code="hammer",
        pattern_name="Martillo",
        direction="BULLISH",
        regime="TREND_DOWN",
        horizon_bars=5,
        samples=4,
        wins=3,
        win_rate=0.75,
        average_net_return=0.01,
        average_win=0.02,
        average_loss=-0.01,
        status="SUPPORTED",
    )
    analysis = SimpleNamespace(
        symbol="EURUSD",
        timeframe="15m",
        pattern_performance=[evidence],
    )
    assert repository.upsert_analysis(analysis) == 1
    analysis.pattern_performance = [
        evidence.model_copy(update={"samples": 5, "wins": 4, "win_rate": 0.8})
    ]
    repository.upsert_analysis(analysis)
    rows = repository.recent()
    assert len(rows) == 1
    assert rows[0]["samples"] == 5
    assert rows[0]["win_rate"] == 0.8
