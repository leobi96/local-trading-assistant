from datetime import datetime, timezone

import pytest

from local_trading_assistant.backtesting.metrics import (
    calculate_metrics,
    maximum_drawdown,
    maximum_losing_streak,
)
from local_trading_assistant.backtesting.models import BacktestTrade


def trade(pnl: float, fee: float = 1) -> BacktestTrade:
    now = datetime.now(timezone.utc)
    return BacktestTrade(
        entry_time=now,
        exit_time=now,
        entry_price=100,
        exit_price=100 + pnl,
        quantity=1,
        entry_fee=fee / 2,
        exit_fee=fee / 2,
        gross_pnl=pnl + fee,
        net_pnl=pnl,
        exit_reason="test",
        capital_before_entry=1000,
        allocation_fraction=0.25,
    )


def test_metrics_cover_required_statistics():
    trades = [trade(10), trade(-5), trade(-2), trade(4)]
    metrics = calculate_metrics(1000, 1007, trades, [1000, 1010, 1005, 1003, 1007])
    assert metrics["trade_count"] == 4
    assert metrics["win_rate"] == 0.5
    assert metrics["average_win"] == 7
    assert metrics["average_loss"] == -3.5
    assert metrics["expectancy"] == pytest.approx(1.75)
    assert metrics["profit_factor"] == 2
    assert metrics["maximum_losing_streak"] == 2
    assert metrics["total_fees"] == 4
    assert metrics["result_after_fees"] == 7


def test_drawdown_is_percentage_from_running_peak():
    assert maximum_drawdown([100, 120, 90, 110]) == pytest.approx(0.25)
    assert maximum_losing_streak([1, -1, -2, 3, -1]) == 2
