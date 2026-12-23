from datetime import date, datetime, timezone
from enum import Enum

from local_trading_assistant.core.json_safe import to_json_compatible


class SampleAction(str, Enum):
    HOLD = "HOLD"


def test_nested_audit_values_are_json_compatible():
    result = to_json_compatible(
        {
            "timestamp": datetime(2026, 7, 31, 4, 50),
            "day": date(2026, 7, 31),
            "action": SampleAction.HOLD,
            "nested": [
                {"aware": datetime(2026, 7, 31, tzinfo=timezone.utc)}
            ],
            "invalid_number": float("inf"),
        }
    )

    assert result["timestamp"] == "2026-07-31T04:50:00+00:00"
    assert result["day"] == "2026-07-31"
    assert result["action"] == "HOLD"
    assert result["nested"][0]["aware"].endswith("+00:00")
    assert result["invalid_number"] is None
