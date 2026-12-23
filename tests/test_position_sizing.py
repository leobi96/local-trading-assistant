from local_trading_assistant.risk.models import MarketConstraints
from local_trading_assistant.risk.position_sizing import (
    NO_OPERAR,
    calculate_position_size,
)


def constraints(**updates):
    values = {
        "minimum_amount": 0.00001,
        "minimum_cost": 5,
        "amount_precision": 4,
        "price_precision": 2,
    }
    values.update(updates)
    return MarketConstraints(**values)


def size(capital=1000, available=1000, **updates):
    values = {
        "symbol": "BTC/USDT",
        "capital": capital,
        "available_cash": available,
        "entry_price": 100,
        "stop_loss": 98,
        "take_profit": 103,
        "risk_fraction": 0.005,
        "maximum_capital_fraction": 0.25,
        "commission_rate": 0.001,
        "slippage_rate": 0.0005,
        "constraints": constraints(),
        "entry_reason": "Prueba",
    }
    values.update(updates)
    return calculate_position_size(**values)


def test_position_size_respects_risk_and_capital_limit():
    plan = size()
    assert plan.allowed
    assert plan.risk_dollars <= 5
    assert plan.capital_used <= 250.01
    assert plan.remaining_cash > 749
    assert plan.stop_loss > 0


def test_small_capital_does_not_raise_risk_to_reach_exchange_minimum():
    plan = size(
        capital=10,
        available=10,
        constraints=constraints(minimum_cost=10),
    )
    assert not plan.allowed
    assert plan.reason == NO_OPERAR


def test_quantity_is_rounded_down_to_market_precision():
    plan = size(constraints=constraints(amount_precision=3))
    assert plan.allowed
    assert plan.quantity == round(plan.quantity, 3)
    assert len(str(plan.quantity).partition(".")[2]) <= 3
