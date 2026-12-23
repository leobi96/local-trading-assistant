from __future__ import annotations

from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.core.models import TradingSignal


def build_manual_demo_diagnostic_signal(
    observed: TradingSignal,
    *,
    minimum_score: float,
) -> TradingSignal:
    """Create a clearly labelled manual demo request; never submits an order."""

    metadata = dict(observed.metadata)
    metadata.update(
        {
            "diagnostic": True,
            "original_action": observed.action.value,
            "original_score": observed.score,
        }
    )
    return observed.model_copy(
        update={
            "action": SignalAction.BUY,
            "score": max(float(minimum_score), observed.score),
            "reasons_for": [
                "Prueba técnica manual solicitada para validar MT5 demo."
            ],
            "reasons_against": [
                "No es una recomendación de mercado ni demuestra rentabilidad."
            ],
            "confidence": 0.0,
            "source": "manual_diagnostic",
            "metadata": metadata,
        }
    )
