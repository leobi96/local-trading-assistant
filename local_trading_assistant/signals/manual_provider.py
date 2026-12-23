from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.signals.base_provider import SignalProvider


class ManualSignalProvider(SignalProvider):
    """Valida una señal manual; en Fase 1 solo puede mostrarse."""

    def get_signal(self, signal: TradingSignal) -> TradingSignal:
        return signal.model_copy(update={"source": "manual"})
