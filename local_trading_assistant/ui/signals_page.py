from __future__ import annotations

import pandas as pd
import streamlit as st

from local_trading_assistant.core.models import TradingSignal


def render_signal(signal: TradingSignal) -> None:
    st.subheader("Señal técnica")
    left, middle, right = st.columns(3)
    left.metric("Acción", signal.action.value)
    middle.metric("Puntuación", f"{signal.score:.0f}/100")
    right.metric("Confianza técnica", f"{signal.confidence:.0%}")
    if signal.source == "professional_multi_factor":
        professional = st.columns(4)
        professional[0].metric(
            "Alcista", f"{signal.metadata.get('bullish_score', 0):.0f}/100"
        )
        professional[1].metric(
            "Bajista", f"{signal.metadata.get('bearish_score', 0):.0f}/100"
        )
        professional[2].metric(
            "Calidad", f"{signal.metadata.get('quality_score', 0):.0f}/100"
        )
        professional[3].metric(
            "Régimen", str(signal.metadata.get("regime", "UNKNOWN"))
        )
    st.caption(
        f"Precio observado: {signal.observed_price:,.4f} · "
        f"Hora UTC: {signal.timestamp.isoformat()} · Fuente: {signal.source}"
    )
    positive, negative = st.columns(2)
    with positive:
        st.markdown("**Razones a favor**")
        for reason in signal.reasons_for:
            st.success(reason)
    with negative:
        st.markdown("**Razones en contra**")
        for reason in signal.reasons_against:
            st.warning(reason)
    st.dataframe(
        pd.DataFrame(
            [{"Indicador": key, "Valor": value} for key, value in signal.indicators.items()]
        ),
        hide_index=True,
        use_container_width=True,
    )
    if signal.source == "professional_multi_factor":
        st.markdown("**Estadísticas del mercado**")
        st.dataframe(
            pd.DataFrame(
                [
                    {"Estadística": key, "Valor": value}
                    for key, value in signal.metadata.get(
                        "statistics", {}
                    ).items()
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    st.warning(
        "La señal es informativa, no constituye asesoramiento financiero ni promete ganancias."
    )
