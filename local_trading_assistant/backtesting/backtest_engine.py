from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from local_trading_assistant.backtesting.metrics import calculate_metrics
from local_trading_assistant.backtesting.models import (
    BacktestConfig,
    BacktestResult,
    BacktestTrade,
)
from local_trading_assistant.config.settings import StrategySettings
from local_trading_assistant.core.exceptions import IncompleteMarketDataError
from local_trading_assistant.strategies.indicators import calculate_indicators

TIMEFRAME_MINUTES = {"15m": 15, "1h": 60}


class BacktestEngine:
    """Simulador spot de una posición que ejecuta señales en la vela siguiente."""

    def __init__(self, strategy: StrategySettings) -> None:
        self.strategy = strategy

    def prepare_signal_frame(
        self, candles: pd.DataFrame, higher_timeframe: pd.DataFrame
    ) -> pd.DataFrame:
        if len(candles) < 60 or len(higher_timeframe) < 60:
            raise IncompleteMarketDataError("El backtest necesita al menos 60 velas")
        primary = calculate_indicators(
            candles.sort_values("timestamp").reset_index(drop=True),
            self.strategy.indicators,
        )
        higher = calculate_indicators(
            higher_timeframe.sort_values("timestamp").reset_index(drop=True),
            self.strategy.indicators,
        )
        timeframe = str(primary.iloc[0].get("timeframe", "15m"))
        primary_delta = pd.Timedelta(minutes=TIMEFRAME_MINUTES.get(timeframe, 15))
        primary["decision_time"] = pd.to_datetime(primary["timestamp"], utc=True) + primary_delta

        higher_view = higher[["timestamp", "ema_fast", "ema_slow"]].copy()
        higher_view["higher_available_at"] = (
            pd.to_datetime(higher_view["timestamp"], utc=True) + pd.Timedelta(hours=1)
        )
        higher_view["higher_trend"] = (
            higher_view["ema_fast"] > higher_view["ema_slow"]
        )
        merged = pd.merge_asof(
            primary.sort_values("decision_time"),
            higher_view[["higher_available_at", "higher_trend"]].sort_values(
                "higher_available_at"
            ),
            left_on="decision_time",
            right_on="higher_available_at",
            direction="backward",
            allow_exact_matches=True,
        )

        weights = self.strategy.weights
        merged["score"] = 0.0
        merged["score"] += (
            (merged["ema_fast"] > merged["ema_slow"]).astype(float) * weights.ema_trend
        )
        merged["score"] += (
            (
                (merged["macd"] > merged["macd_signal"])
                & (merged["macd_histogram"] > merged["macd_histogram"].shift(1))
            ).astype(float)
            * weights.macd
        )
        merged["score"] += (
            merged["rsi"].between(
                self.strategy.rsi_favorable_min,
                self.strategy.rsi_favorable_max,
                inclusive="both",
            ).astype(float)
            * weights.rsi
        )
        merged["score"] += (
            (merged["close"] > merged["ema_fast"]).astype(float)
            * weights.price_above_ema
        )
        merged["score"] += (
            (merged["volume"] > merged["volume_average"]).astype(float) * weights.volume
        )
        merged["score"] += (
            merged["higher_trend"].fillna(False).astype(float)
            * weights.higher_timeframe
        )
        merged["blocked"] = (
            (merged["rsi"] >= self.strategy.rsi_extreme_high)
            | (
                (merged["high"] - merged["low"])
                > merged["atr"] * self.strategy.abnormal_candle_atr_multiple
            )
            | (
                merged["volume"]
                < merged["volume_average"] * self.strategy.minimum_volume_ratio
            )
            | merged["volume_average"].isna()
            | merged["higher_trend"].isna()
        )
        return merged

    def run(
        self,
        candles: pd.DataFrame,
        higher_timeframe: pd.DataFrame,
        config: BacktestConfig,
        segment: str = "full",
    ) -> BacktestResult:
        frame = self.prepare_signal_frame(candles, higher_timeframe)
        cash = config.initial_capital
        quantity = 0.0
        entry_price = entry_fee = 0.0
        capital_before_entry = 0.0
        entry_time: datetime | None = None
        pending: str | None = None
        trades: list[BacktestTrade] = []
        equity_curve: list[dict[str, float | str]] = []
        score_series: list[dict[str, float | str]] = []

        for index, row in frame.iterrows():
            timestamp = _utc_datetime(row["timestamp"])
            open_price = float(row["open"])

            if pending == "BUY" and quantity == 0:
                capital_before_entry = cash
                entry_price = open_price * (1 + config.slippage_rate)
                allocation = cash * config.capital_fraction
                quantity = allocation / (entry_price * (1 + config.commission_rate))
                entry_fee = quantity * entry_price * config.commission_rate
                cash -= quantity * entry_price + entry_fee
                entry_time = timestamp
            elif pending == "SELL" and quantity > 0:
                exit_price = open_price * (1 - config.slippage_rate)
                exit_fee = quantity * exit_price * config.commission_rate
                proceeds = quantity * exit_price - exit_fee
                cash += proceeds
                gross_pnl = quantity * (exit_price - entry_price)
                trades.append(
                    BacktestTrade(
                        entry_time=entry_time,
                        exit_time=timestamp,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        quantity=quantity,
                        entry_fee=entry_fee,
                        exit_fee=exit_fee,
                        gross_pnl=gross_pnl,
                        net_pnl=gross_pnl - entry_fee - exit_fee,
                        exit_reason="Señal contraria",
                        capital_before_entry=capital_before_entry,
                        allocation_fraction=(
                            quantity * entry_price / capital_before_entry
                            if capital_before_entry
                            else 0
                        ),
                    )
                )
                quantity = 0.0
                entry_time = None
            pending = None

            score = float(row["score"])
            score_series.append({"timestamp": timestamp.isoformat(), "score": score})
            equity = cash + quantity * float(row["close"])
            equity_curve.append({"timestamp": timestamp.isoformat(), "equity": equity})

            # La decisión se toma al cierre de esta vela y se ejecuta en la próxima.
            if index < len(frame) - 1:
                if (
                    quantity == 0
                    and score >= config.minimum_buy_score
                    and not bool(row["blocked"])
                ):
                    pending = "BUY"
                elif quantity > 0 and score <= config.exit_score:
                    pending = "SELL"

        if quantity > 0:
            last = frame.iloc[-1]
            timestamp = _utc_datetime(last["decision_time"])
            exit_price = float(last["close"]) * (1 - config.slippage_rate)
            exit_fee = quantity * exit_price * config.commission_rate
            cash += quantity * exit_price - exit_fee
            gross_pnl = quantity * (exit_price - entry_price)
            trades.append(
                BacktestTrade(
                    entry_time=entry_time,
                    exit_time=timestamp,
                    entry_price=entry_price,
                    exit_price=exit_price,
                    quantity=quantity,
                    entry_fee=entry_fee,
                    exit_fee=exit_fee,
                    gross_pnl=gross_pnl,
                    net_pnl=gross_pnl - entry_fee - exit_fee,
                    exit_reason="Fin del periodo",
                    capital_before_entry=capital_before_entry,
                    allocation_fraction=(
                        quantity * entry_price / capital_before_entry
                        if capital_before_entry
                        else 0
                    ),
                )
            )
            equity_curve[-1]["equity"] = cash

        equity_values = [float(point["equity"]) for point in equity_curve]
        return BacktestResult(
            config=config,
            started_at=_utc_datetime(frame.iloc[0]["timestamp"]),
            ended_at=_utc_datetime(frame.iloc[-1]["decision_time"]),
            metrics=calculate_metrics(
                config.initial_capital, cash, trades, equity_values
            ),
            trades=trades,
            equity_curve=equity_curve,
            signal_scores=score_series,
            segment=segment,
        )


def _utc_datetime(value) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    else:
        timestamp = timestamp.tz_convert("UTC")
    return timestamp.to_pydatetime()
