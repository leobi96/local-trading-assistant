from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_DOWN

from local_trading_assistant.risk.models import MarketConstraints, TradePlan

NO_OPERAR = "NO OPERAR: el capital disponible no permite una operación segura."


def floor_to_precision(value: float, precision: int) -> float:
    quantum = Decimal("1").scaleb(-precision)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_DOWN))


def ceil_to_precision(value: float, precision: int) -> float:
    quantum = Decimal("1").scaleb(-precision)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_CEILING))


def calculate_position_size(
    *,
    symbol: str,
    capital: float,
    available_cash: float,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    risk_fraction: float,
    maximum_capital_fraction: float,
    commission_rate: float,
    slippage_rate: float,
    constraints: MarketConstraints,
    entry_reason: str,
) -> TradePlan:
    execution_price = ceil_to_precision(
        entry_price * (1 + slippage_rate), constraints.price_precision
    )
    safe_stop = ceil_to_precision(stop_loss, constraints.price_precision)
    safe_take_profit = ceil_to_precision(
        take_profit, constraints.price_precision
    )
    distance = execution_price - safe_stop
    if distance <= 0:
        return TradePlan(
            allowed=False,
            reason="NO OPERAR: el stop loss debe estar por debajo de la entrada.",
            symbol=symbol,
            entry_price=entry_price,
        )
    maximum_loss = capital * risk_fraction
    risk_quantity = maximum_loss / distance
    maximum_total_cost = min(
        capital * maximum_capital_fraction,
        available_cash,
    )
    capital_quantity = maximum_total_cost / (
        execution_price * (1 + commission_rate)
    )
    quantity = floor_to_precision(
        min(risk_quantity, capital_quantity), constraints.amount_precision
    )
    notional = quantity * execution_price
    fee = notional * commission_rate
    slippage = quantity * (execution_price - entry_price)
    total_cost = notional + fee
    remaining = available_cash - total_cost
    if (
        quantity <= 0
        or quantity < constraints.minimum_amount
        or notional < constraints.minimum_cost
        or remaining < -1e-9
    ):
        return TradePlan(
            allowed=False,
            reason=NO_OPERAR,
            symbol=symbol,
            entry_price=entry_price,
            remaining_cash=available_cash,
        )
    risk_dollars = quantity * distance
    return TradePlan(
        allowed=True,
        reason="Operación compatible con los límites de riesgo.",
        symbol=symbol,
        entry_price=execution_price,
        quantity=quantity,
        stop_loss=safe_stop,
        take_profit=safe_take_profit,
        risk_dollars=risk_dollars,
        risk_percentage=risk_dollars / capital,
        estimated_fee=fee,
        estimated_slippage=slippage,
        capital_used=total_cost,
        remaining_cash=max(0, remaining),
        entry_reason=entry_reason,
    )
