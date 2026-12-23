from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from local_trading_assistant.backtesting.backtest_engine import BacktestEngine
from local_trading_assistant.backtesting.models import BacktestConfig, BacktestResult


@dataclass(frozen=True)
class DatasetSplit:
    development: pd.DataFrame
    validation: pd.DataFrame
    out_of_sample: pd.DataFrame


def split_dataset(
    candles: pd.DataFrame,
    development_fraction: float = 0.60,
    validation_fraction: float = 0.20,
) -> DatasetSplit:
    ordered = candles.sort_values("timestamp").reset_index(drop=True)
    development_end = int(len(ordered) * development_fraction)
    validation_end = development_end + int(len(ordered) * validation_fraction)
    return DatasetSplit(
        development=ordered.iloc[:development_end].copy(),
        validation=ordered.iloc[development_end:validation_end].copy(),
        out_of_sample=ordered.iloc[validation_end:].copy(),
    )


def run_walk_forward(
    engine: BacktestEngine,
    candles: pd.DataFrame,
    higher_timeframe: pd.DataFrame,
    config: BacktestConfig,
    development_window: int,
    validation_window: int,
    step: int | None = None,
) -> list[BacktestResult]:
    """Evalúa parámetros fijos en ventanas futuras; no optimiza con el test."""
    if development_window < 60 or validation_window < 60:
        raise ValueError("Las ventanas walk-forward son demasiado pequeñas")
    ordered = candles.sort_values("timestamp").reset_index(drop=True)
    step = step or validation_window
    results: list[BacktestResult] = []
    start = 0
    fold = 1
    while start + development_window + validation_window <= len(ordered):
        validation_start = start + development_window
        validation_end = validation_start + validation_window
        # Los parámetros son fijos en Fase 2. Desarrollo queda aislado y las
        # métricas se calculan exclusivamente sobre la ventana futura.
        evaluation = ordered.iloc[validation_start:validation_end].copy()
        result = engine.run(
            evaluation,
            higher_timeframe,
            config,
            segment=f"walk_forward_{fold}",
        )
        results.append(result)
        start += step
        fold += 1
    return results
