from __future__ import annotations

from pydantic import BaseModel, Field

from local_trading_assistant.analysis.scanner import ProfessionalScanReport
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.security import redact_secrets


class CapitalEligibility(BaseModel):
    symbol: str
    category: str
    affordable: bool
    operating_capital: float = Field(ge=0)
    maximum_notional: float = Field(ge=0)
    minimum_volume: float = Field(ge=0)
    minimum_notional: float = Field(ge=0)
    required_capital: float = Field(ge=0)
    reason: str


def evaluate_capital_eligibility(
    report: ProfessionalScanReport,
    broker,
    settings: AppSettings,
) -> dict[str, CapitalEligibility]:
    """Clasifica el lote mínimo sin sustituir el plan de riesgo definitivo."""
    account = broker.snapshot.account
    configured = settings.mt5.demo_operating_capital
    operating_capital = min(
        float(account.equity),
        float(configured) if configured is not None else float(account.equity),
    )
    maximum_notional = (
        operating_capital * settings.mt5.maximum_notional_fraction
    )
    statuses: dict[str, CapitalEligibility] = {}
    for analysis in report.analyses:
        if analysis.symbol in statuses:
            continue
        try:
            ticker = broker.ticker(analysis.symbol)
            constraints = broker.constraints(analysis.symbol)
            minimum_volume = float(constraints["minimum_amount"])
            notional_for_one_lot = broker.notional_for_one_lot(
                analysis.symbol, float(ticker["ask"])
            )
            minimum_notional = notional_for_one_lot * minimum_volume
            required_capital = (
                minimum_notional
                / settings.mt5.maximum_notional_fraction
            )
            affordable = minimum_notional <= maximum_notional + 1e-8
            reason = (
                "El lote mínimo cabe dentro del límite de exposición."
                if affordable
                else (
                    "El lote mínimo supera la exposición permitida; "
                    "no se aumentará el riesgo."
                )
            )
        except Exception as exc:
            minimum_volume = 0.0
            minimum_notional = 0.0
            required_capital = 0.0
            affordable = False
            reason = (
                "No se pudo validar el tamaño mínimo: "
                f"{redact_secrets(exc)}"
            )
        statuses[analysis.symbol] = CapitalEligibility(
            symbol=analysis.symbol,
            category=analysis.category,
            affordable=affordable,
            operating_capital=operating_capital,
            maximum_notional=maximum_notional,
            minimum_volume=minimum_volume,
            minimum_notional=minimum_notional,
            required_capital=required_capital,
            reason=reason,
        )
    return statuses
