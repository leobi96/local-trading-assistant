from __future__ import annotations

from pydantic import BaseModel


class ReadinessCriterion(BaseModel):
    key: str
    label: str
    passed: bool
    value: str
    required: str


class ReadinessReport(BaseModel):
    ready: bool
    criteria: list[ReadinessCriterion]
