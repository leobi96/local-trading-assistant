from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_DOWN

from local_trading_assistant.config.settings import Mt5Settings, RiskSettings
from local_trading_assistant.mt5.execution_models import Mt5TradePlan
from local_trading_assistant.risk.position_sizing import NO_OPERAR


def calculate_mt5_long_plan(
    *,
    symbol: str,
    equity: float,
    free_margin: float,
    entry_price: float,
    atr: float,
    spread_rate: float,
    volume_min: float,
    volume_step: float,
    volume_max: float,
    contract_size: float,
    price_precision: int,
    minimum_stop_distance: float,
    loss_for_one_lot: float,
    margin_for_one_lot: float,
    risk: RiskSettings,
    settings: Mt5Settings,
    notional_for_one_lot: float | None = None,
) -> Mt5TradePlan:
    if equity <= 0 or free_margin <= 0 or entry_price <= 0 or atr <= 0:
        return _blocked(symbol, "NO OPERAR: cuenta o datos MT5 inválidos.")
    if spread_rate > risk.maximum_spread_rate:
        return _blocked(symbol, "NO OPERAR: el spread es demasiado alto.")
    stop_loss = _ceil_precision(
        entry_price - atr * risk.stop_atr_multiple, price_precision
    )
    if entry_price - stop_loss < minimum_stop_distance:
        return _blocked(
            symbol, "NO OPERAR: el stop está demasiado cerca para este mercado."
        )
    if stop_loss <= 0 or loss_for_one_lot >= 0:
        return _blocked(symbol, "NO OPERAR: no se pudo calcular un stop seguro.")
    risk_budget = equity * risk.risk_per_trade
    by_risk = risk_budget / abs(loss_for_one_lot)
    notional_per_lot = (
        notional_for_one_lot
        if notional_for_one_lot is not None
        else contract_size * entry_price
    )
    if notional_per_lot <= 0:
        return _blocked(
            symbol, "NO OPERAR: no se pudo calcular la exposición real."
        )
    by_notional = (
        equity * settings.maximum_notional_fraction
    ) / notional_per_lot
    by_margin = (
        free_margin * settings.maximum_margin_fraction / margin_for_one_lot
        if margin_for_one_lot > 0
        else 0
    )
    volume = _floor_step(
        min(by_risk, by_notional, by_margin, volume_max), volume_step
    )
    if volume < volume_min or volume <= 0:
        requirements = {
            "riesgo del stop": (
                abs(loss_for_one_lot)
                * volume_min
                / risk.risk_per_trade
            ),
            "exposición sin apalancar": (
                notional_per_lot
                * volume_min
                / settings.maximum_notional_fraction
            ),
            "margen permitido": (
                margin_for_one_lot
                * volume_min
                / settings.maximum_margin_fraction
                if margin_for_one_lot > 0
                else float("inf")
            ),
        }
        limiting_factor, minimum_capital = max(
            requirements.items(), key=lambda item: item[1]
        )
        detail = (
            f"{NO_OPERAR} Capital operativo ${equity:,.2f}; "
            f"el lote mínimo requeriría aproximadamente "
            f"${minimum_capital:,.2f} por {limiting_factor}."
            if minimum_capital != float("inf")
            else NO_OPERAR
        )
        return _blocked(symbol, detail)
    take_profit = _ceil_precision(
        entry_price + ((entry_price - stop_loss) * risk.reward_risk_ratio),
        price_precision,
    )
    risk_dollars = abs(loss_for_one_lot) * volume
    notional = notional_per_lot * volume
    margin = margin_for_one_lot * volume
    if notional > equity * settings.maximum_notional_fraction + 1e-8:
        return _blocked(symbol, "NO OPERAR: la exposición supera el límite.")
    return Mt5TradePlan(
        allowed=True,
        reason="Plan MT5 demo compatible con riesgo y exposición sin apalancar.",
        symbol=symbol,
        volume=volume,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_dollars=risk_dollars,
        risk_percentage=risk_dollars / equity,
        notional=notional,
        margin=margin,
    )


def _floor_step(value: float, step: float) -> float:
    if step <= 0:
        return 0
    units = (Decimal(str(value)) / Decimal(str(step))).to_integral_value(
        rounding=ROUND_DOWN
    )
    return float(units * Decimal(str(step)))


def _ceil_precision(value: float, precision: int) -> float:
    quantum = Decimal("1").scaleb(-precision)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_CEILING))


def _blocked(symbol: str, reason: str) -> Mt5TradePlan:
    return Mt5TradePlan(allowed=False, reason=reason, symbol=symbol)
