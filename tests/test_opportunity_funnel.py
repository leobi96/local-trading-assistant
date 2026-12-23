from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from local_trading_assistant.analysis.models import (
    MarketRegime,
    MultiTimeframeContext,
    ProfessionalAnalysis,
)
from local_trading_assistant.analysis.opportunity_funnel import (
    Mt5OpportunityFunnelService,
)
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)


def _factory():
    engine = create_database_engine("sqlite:///:memory:")
    initialize_database(engine)
    return create_session_factory(engine)


def test_funnel_advances_unique_candle_without_counting_it_twice(settings):
    factory = _factory()
    service = Mt5OpportunityFunnelService(factory, settings)
    timestamp = datetime(2026, 7, 31, 18, 0, tzinfo=timezone.utc)
    eur_waiting = _analysis(timestamp, "EURUSD", m15=True, m5=False)
    report = SimpleNamespace(
        analyses=[
            eur_waiting,
            _analysis(timestamp, "US30", m15=True, m5=True, score=90),
            _analysis(timestamp, "ETHUSD", m15=False, m5=False, score=50),
        ],
        errors={},
    )
    capital = {
        "EURUSD": SimpleNamespace(affordable=True),
        "US30": SimpleNamespace(affordable=False),
        "ETHUSD": SimpleNamespace(affordable=True),
    }

    first = service.process(
        report,
        capital_eligibility=capital,
        cycle_result={"action": "HOLD"},
        now=timestamp + timedelta(minutes=1),
    )
    duplicate = service.process(
        report,
        capital_eligibility=capital,
        cycle_result={"action": "HOLD"},
        now=timestamp + timedelta(minutes=2),
    )

    assert first["unique_opportunities"] == 3
    assert first["reached"]["M15_CONFIRMED"] == 1
    assert first["new_m15_symbols"] == ["EURUSD"]
    assert duplicate["unique_opportunities"] == 3
    assert duplicate["new_m15_symbols"] == []
    assert first["blocked_by"]["CAPITAL_INCOMPATIBLE"] == 1
    assert first["blocked_by"]["SCORE_OR_QUALITY"] == 1

    triggered_report = SimpleNamespace(
        analyses=[
            _analysis(timestamp, "EURUSD", m15=False, m5=True),
        ],
        errors={},
    )
    submitted = service.process(
        triggered_report,
        capital_eligibility=capital,
        cycle_result={"action": "SUBMITTED", "symbol": "EURUSD"},
        staged_setup={"triggered_symbols": ["EURUSD"]},
        now=timestamp + timedelta(minutes=6),
    )

    assert submitted["unique_opportunities"] == 3
    assert submitted["reached"]["ORDER_SUBMITTED"] == 1
    assert submitted["new_m5_symbols"] == ["EURUSD"]


def test_weekend_schedule_separates_closed_from_stale_crypto(settings):
    factory = _factory()
    service = Mt5OpportunityFunnelService(factory, settings)
    friday_after_close = datetime(
        2026, 7, 31, 22, 30, tzinfo=timezone.utc
    )
    report = SimpleNamespace(
        analyses=[
            _analysis(
                friday_after_close,
                "BTCUSD",
                m15=False,
                m5=False,
                score=40,
            )
        ],
        errors={
            "EURUSD": "precio reciente no disponible",
            "ETHUSD": "velas atrasadas",
        },
    )

    result = service.process(
        report,
        capital_eligibility={
            "BTCUSD": SimpleNamespace(affordable=False)
        },
        cycle_result={"action": "HOLD"},
        now=friday_after_close,
    )
    availability = {
        item["symbol"]: item["status"]
        for item in result["availability"]
    }

    assert availability["BTCUSD"] == "OPEN"
    assert availability["EURUSD"] == "CLOSED"
    assert availability["US500"] == "CLOSED"
    assert availability["ETHUSD"] == "STALE"
    assert result["low_coverage"] is True


def _analysis(
    timestamp: datetime,
    symbol: str,
    *,
    m15: bool,
    m5: bool,
    score: float = 75,
) -> ProfessionalAnalysis:
    context = MultiTimeframeContext(
        zone_bias="DEMAND",
        higher_timeframe_bias="BULLISH",
        hourly_structure="BULLISH",
        fifteen_minute_confirmation=m15,
        five_minute_entry=m5,
        long_ready=m15 and m5,
        daily_support=90,
        daily_resistance=110,
        four_hour_support=95,
        four_hour_resistance=108,
        fifteen_minute_timestamp=timestamp,
        five_minute_timestamp=timestamp,
    )
    return ProfessionalAnalysis(
        symbol=symbol,
        category=(
            "cripto_cfd"
            if symbol in {"BTCUSD", "ETHUSD"}
            else "indices" if symbol == "US30" else "forex"
        ),
        timeframe="15m",
        timestamp=timestamp,
        price=100,
        action=SignalAction.HOLD,
        bullish_score=score,
        bearish_score=10,
        quality_score=100,
        confidence=0.7,
        regime=MarketRegime.TREND_UP,
        statistics={},
        indicators={},
        reasons=["test"],
        warnings=[],
        execution_eligible=False,
        multi_timeframe=context,
    )
