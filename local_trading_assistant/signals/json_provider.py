from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.signals.base_provider import SignalProvider


class JsonSignalProvider(SignalProvider):
    """Convierte JSON validado en señal; nunca ejecuta órdenes."""

    def get_signal(self, payload: str) -> TradingSignal:
        signal = TradingSignal.model_validate_json(payload)
        return signal.model_copy(update={"source": "json"})
