from abc import ABC, abstractmethod

from local_trading_assistant.core.models import TradingSignal


class SignalProvider(ABC):
    @abstractmethod
    def get_signal(self, *args, **kwargs) -> TradingSignal:
        """Produce una señal informativa, nunca una orden."""
