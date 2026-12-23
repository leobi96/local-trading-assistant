from local_trading_assistant.ui.easy_mode_page import (
    _capital_aware_decision,
    _format_utc_clock,
)


def test_easy_mode_distinguishes_presignal_and_capital_block():
    assert (
        _capital_aware_decision(
            {"action": "HOLD", "bullish_score": 75},
            {"affordable": True},
            70,
        )
        == "PRESEÑAL"
    )
    assert (
        _capital_aware_decision(
            {"action": "BUY", "bullish_score": 80},
            {"affordable": False},
            70,
        )
        == "BLOQUEADA CAPITAL"
    )
    assert (
        _capital_aware_decision(
            {"action": "BUY", "bullish_score": 80},
            {"affordable": True},
            70,
        )
        == "CANDIDATA VIABLE"
    )


def test_easy_mode_formats_normalized_utc_in_user_timezone():
    assert (
        _format_utc_clock(
            "2026-07-29T21:45:00+00:00",
            "America/Guatemala",
        )
        == "15:45"
    )
