from __future__ import annotations

import numpy as np
import pandas as pd

from local_trading_assistant.backtesting.backtest_engine import BacktestEngine
from local_trading_assistant.backtesting.models import BacktestConfig


def make_config(**updates) -> BacktestConfig:
    values = {
        "symbol": "BTC/USDT",
        "timeframe": "15m",
        "initial_capital": 1000,
        "commission_rate": 0.001,
        "slippage_rate": 0.0005,
        "capital_fraction": 0.25,
        "minimum_buy_score": 0,
        "exit_score": 100,
    }
    values.update(updates)
    return BacktestConfig(**values)


def make_tradable(candles):
    frame = candles.copy()
    index = np.arange(len(frame))
    frame["close"] = 100 + index * 0.05 + np.sin(index / 3) * 2
    frame["open"] = frame["close"] - 0.05
    frame["high"] = frame[["open", "close"]].max(axis=1) + 0.4
    frame["low"] = frame[["open", "close"]].min(axis=1) - 0.4
    frame["volume"] = 100 + (index % 7) * 5
    return frame


def test_trade_executes_on_next_candle_open(
    settings, rising_candles, rising_hourly_candles
):
    rising_candles = make_tradable(rising_candles)
    engine = BacktestEngine(settings.strategy)
    frame = engine.prepare_signal_frame(rising_candles, rising_hourly_candles)
    first_valid = frame.index[~frame["blocked"]].min()
    result = engine.run(
        rising_candles,
        rising_hourly_candles,
        make_config(commission_rate=0, slippage_rate=0),
    )
    assert result.trades
    trade = result.trades[0]
    assert trade.entry_time == pd.Timestamp(
        rising_candles.iloc[first_valid + 1]["timestamp"]
    ).to_pydatetime()
    assert trade.entry_price == rising_candles.iloc[first_valid + 1]["open"]


def test_future_price_change_does_not_change_past_scores(
    settings, rising_candles, rising_hourly_candles
):
    engine = BacktestEngine(settings.strategy)
    original = engine.prepare_signal_frame(rising_candles, rising_hourly_candles)
    changed = rising_candles.copy()
    cutoff = 130
    changed.loc[cutoff:, ["open", "high", "low", "close"]] *= 8
    recalculated = engine.prepare_signal_frame(changed, rising_hourly_candles)
    np.testing.assert_allclose(
        original.loc[: cutoff - 1, "score"],
        recalculated.loc[: cutoff - 1, "score"],
    )
    assert original.loc[: cutoff - 1, "blocked"].equals(
        recalculated.loc[: cutoff - 1, "blocked"]
    )


def test_future_hourly_change_does_not_change_past_scores(
    settings, rising_candles, rising_hourly_candles
):
    engine = BacktestEngine(settings.strategy)
    original = engine.prepare_signal_frame(rising_candles, rising_hourly_candles)
    changed = rising_hourly_candles.copy()
    future_start = changed["timestamp"].iloc[-20]
    changed.loc[changed["timestamp"] >= future_start, ["close", "high"]] *= 5
    recalculated = engine.prepare_signal_frame(rising_candles, changed)
    unaffected = original["decision_time"] < (future_start + pd.Timedelta(hours=1))
    np.testing.assert_allclose(
        original.loc[unaffected, "score"],
        recalculated.loc[unaffected, "score"],
    )


def test_commission_and_slippage_reduce_final_capital(
    settings, rising_candles, rising_hourly_candles
):
    rising_candles = make_tradable(rising_candles)
    engine = BacktestEngine(settings.strategy)
    without_costs = engine.run(
        rising_candles,
        rising_hourly_candles,
        make_config(commission_rate=0, slippage_rate=0),
    )
    with_costs = engine.run(
        rising_candles,
        rising_hourly_candles,
        make_config(commission_rate=0.002, slippage_rate=0.001),
    )
    assert with_costs.metrics["total_fees"] > 0
    assert with_costs.metrics["final_capital"] < without_costs.metrics["final_capital"]


def test_backtest_never_allocates_more_than_25_percent(
    settings, rising_candles, rising_hourly_candles
):
    rising_candles = make_tradable(rising_candles)
    result = BacktestEngine(settings.strategy).run(
        rising_candles,
        rising_hourly_candles,
        make_config(commission_rate=0, slippage_rate=0),
    )
    for trade in result.trades:
        assert trade.entry_price * trade.quantity <= (
            trade.capital_before_entry * 0.25 + 0.000001
        )
        assert trade.allocation_fraction <= 0.250000001
