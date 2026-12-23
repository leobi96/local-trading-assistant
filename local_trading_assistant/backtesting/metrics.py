from __future__ import annotations

import math

import pandas as pd

from local_trading_assistant.backtesting.models import BacktestTrade


def calculate_metrics(
    initial_capital: float,
    final_capital: float,
    trades: list[BacktestTrade],
    equity_values: list[float],
) -> dict[str, float | int]:
    pnl = [trade.net_pnl for trade in trades]
    wins = [value for value in pnl if value > 0]
    losses = [value for value in pnl if value < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    fees = sum(trade.entry_fee + trade.exit_fee for trade in trades)
    expectation = sum(pnl) / len(pnl) if pnl else 0.0
    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else (math.inf if gross_profit > 0 else 0.0)
    )
    return {
        "initial_capital": initial_capital,
        "final_capital": final_capital,
        "net_profit": final_capital - initial_capital,
        "trade_count": len(trades),
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "average_win": sum(wins) / len(wins) if wins else 0.0,
        "average_loss": sum(losses) / len(losses) if losses else 0.0,
        "expectancy": expectation,
        "profit_factor": profit_factor,
        "maximum_drawdown": maximum_drawdown(equity_values),
        "maximum_losing_streak": maximum_losing_streak(pnl),
        "total_fees": fees,
        "result_after_fees": sum(pnl),
    }


def maximum_drawdown(equity_values: list[float]) -> float:
    if not equity_values:
        return 0.0
    series = pd.Series(equity_values, dtype=float)
    peaks = series.cummax()
    drawdowns = (series - peaks) / peaks.replace(0, pd.NA)
    return abs(float(drawdowns.min())) if not drawdowns.empty else 0.0


def maximum_losing_streak(pnl: list[float]) -> int:
    maximum = current = 0
    for value in pnl:
        current = current + 1 if value < 0 else 0
        maximum = max(maximum, current)
    return maximum
