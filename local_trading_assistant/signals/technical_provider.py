import pandas as pd

from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.signals.base_provider import SignalProvider
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy


class TechnicalIndicatorSignalProvider(SignalProvider):
    def __init__(self, strategy: IndicatorStrategy) -> None:
        self.strategy = strategy

    def get_signal(
        self, candles: pd.DataFrame, higher_timeframe_candles: pd.DataFrame
    ) -> TradingSignal:
        return self.strategy.evaluate(candles, higher_timeframe_candles)
