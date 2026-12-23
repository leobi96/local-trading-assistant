from local_trading_assistant.mt5.risk import calculate_mt5_long_plan


def test_mt5_plan_caps_risk_notional_and_margin(settings):
    mt5 = settings.mt5.model_copy(
        update={"enabled": True, "demo_execution_enabled": True}
    )
    plan = calculate_mt5_long_plan(
        symbol="BTCUSD",
        equity=1000,
        free_margin=1000,
        entry_price=100,
        atr=2,
        spread_rate=0.001,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=100,
        contract_size=1,
        price_precision=2,
        minimum_stop_distance=0.1,
        loss_for_one_lot=-3,
        margin_for_one_lot=10,
        risk=settings.risk,
        settings=mt5,
    )
    assert plan.allowed
    assert plan.risk_dollars <= 1000 * settings.risk.risk_per_trade
    assert plan.notional <= 1000 * mt5.maximum_notional_fraction
    assert plan.margin <= 1000 * mt5.maximum_margin_fraction
    assert plan.stop_loss > 0
    assert plan.take_profit > plan.entry_price


def test_mt5_small_account_never_increases_risk_to_reach_minimum(settings):
    plan = calculate_mt5_long_plan(
        symbol="BTCUSD",
        equity=10,
        free_margin=10,
        entry_price=100_000,
        atr=1000,
        spread_rate=0.001,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=10,
        contract_size=1,
        price_precision=2,
        minimum_stop_distance=0.1,
        loss_for_one_lot=-1500,
        margin_for_one_lot=1000,
        risk=settings.risk,
        settings=settings.mt5,
    )
    assert not plan.allowed
    assert plan.volume == 0
    assert plan.reason.startswith("NO OPERAR")


def test_mt5_fifty_dollar_account_explains_minimum_required_capital(settings):
    plan = calculate_mt5_long_plan(
        symbol="XAUUSD",
        equity=50,
        free_margin=50,
        entry_price=4000,
        atr=20,
        spread_rate=0.001,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=10,
        contract_size=100,
        price_precision=2,
        minimum_stop_distance=0.1,
        loss_for_one_lot=-3000,
        margin_for_one_lot=400,
        risk=settings.risk,
        settings=settings.mt5,
    )
    assert not plan.allowed
    assert "Capital operativo $50.00" in plan.reason
    assert "lote mínimo" in plan.reason
    assert "exposición sin apalancar" in plan.reason


def test_mt5_high_spread_is_blocked(settings):
    plan = calculate_mt5_long_plan(
        symbol="BTCUSD",
        equity=1000,
        free_margin=1000,
        entry_price=100,
        atr=2,
        spread_rate=0.05,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=10,
        contract_size=1,
        price_precision=2,
        minimum_stop_distance=0.1,
        loss_for_one_lot=-3,
        margin_for_one_lot=10,
        risk=settings.risk,
        settings=settings.mt5,
    )
    assert not plan.allowed
    assert "spread" in plan.reason


def test_mt5_broker_minimum_stop_distance_is_respected(settings):
    plan = calculate_mt5_long_plan(
        symbol="BTCUSD",
        equity=1000,
        free_margin=1000,
        entry_price=100,
        atr=0.01,
        spread_rate=0.001,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=10,
        contract_size=1,
        price_precision=2,
        minimum_stop_distance=1,
        loss_for_one_lot=-0.02,
        margin_for_one_lot=10,
        risk=settings.risk,
        settings=settings.mt5,
    )
    assert not plan.allowed
    assert "stop" in plan.reason


def test_mt5_uses_account_currency_notional_for_cross_currency(settings):
    plan = calculate_mt5_long_plan(
        symbol="USDJPY",
        equity=5000,
        free_margin=5000,
        entry_price=160,
        atr=1,
        spread_rate=0.001,
        volume_min=0.01,
        volume_step=0.01,
        volume_max=10,
        contract_size=100_000,
        price_precision=3,
        minimum_stop_distance=0.01,
        loss_for_one_lot=-100,
        margin_for_one_lot=10,
        risk=settings.risk,
        settings=settings.mt5,
        notional_for_one_lot=100_000,
    )
    assert plan.allowed
    assert plan.volume >= 0.01
    assert plan.notional == 1000
