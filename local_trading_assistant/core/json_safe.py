from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from math import isfinite
from typing import Any

from pydantic import BaseModel

from local_trading_assistant.security import redact_secrets


def to_json_compatible(value: Any) -> Any:
    """Recursively converts audit data into safe JSON-compatible values."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return to_json_compatible(value.value)
    if isinstance(value, BaseModel):
        return to_json_compatible(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {
            str(key): to_json_compatible(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [to_json_compatible(item) for item in value]
    item_method = getattr(value, "item", None)
    if callable(item_method):
        try:
            return to_json_compatible(item_method())
        except (TypeError, ValueError):
            pass
    iso_method = getattr(value, "isoformat", None)
    if callable(iso_method):
        try:
            return str(iso_method())
        except (TypeError, ValueError):
            pass
    return redact_secrets(value)
