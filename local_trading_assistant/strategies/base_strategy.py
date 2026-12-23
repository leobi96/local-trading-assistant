from abc import ABC, abstractmethod

import pandas as pd

from local_trading_assistant.core.models import TradingSignal


class BaseStrategy(ABC):
    @abstractmethod
    def evaluate(
        self, candles: pd.DataFrame, higher_timeframe_candles: pd.DataFrame
    ) -> TradingSignal:
        """Evalúa únicamente velas disponibles hasta el momento."""
