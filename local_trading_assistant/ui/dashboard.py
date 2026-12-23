from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.strategies.indicators import calculate_indicators


def render_dashboard(
    signal: TradingSignal,
    candles: pd.DataFrame,
    indicator_settings,
    mode: str = "observer",
    paper_snapshot: dict | None = None,
    connected: bool = True,
) -> None:
    st.subheader("Panel principal")
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Modo activo", mode.upper())
    col2.metric("Símbolo", signal.symbol)
    col3.metric("Precio actual", f"{signal.observed_price:,.4f}")
    col4.metric("Conexión", "Conectado" if connected else "Parcial")
    col5.metric(
        "Emergencia",
        (
            "ACTIVA"
            if paper_snapshot and paper_snapshot["emergency_stop"]
            else "Inactiva"
        ),
    )
    if paper_snapshot:
        capital = st.columns(5)
        capital[0].metric("Capital total", f"${paper_snapshot['total_capital']:,.2f}")
        capital[1].metric(
            "Capital disponible", f"${paper_snapshot['available_cash']:,.2f}"
        )
        used = paper_snapshot["total_capital"] - paper_snapshot["available_cash"]
        capital[2].metric("Capital utilizado", f"${used:,.2f}")
        capital[3].metric(
            "P/L del día", f"${paper_snapshot['realized_pnl_today']:,.2f}"
        )
        remaining_risk = max(
            0,
            paper_snapshot["starting_capital"] * 0.02
            + paper_snapshot["realized_pnl_today"],
        )
        capital[4].metric("Riesgo diario restante", f"${remaining_risk:,.2f}")
        if paper_snapshot["position"]:
            st.info(f"Posición abierta: {paper_snapshot['position']['symbol']}")
    else:
        st.info("Modo observador: no crea operaciones ni modifica el saldo paper.")

    enriched = calculate_indicators(candles, indicator_settings)
    chart = go.Figure()
    chart.add_trace(
        go.Candlestick(
            x=enriched["timestamp"],
            open=enriched["open"],
            high=enriched["high"],
            low=enriched["low"],
            close=enriched["close"],
            name="Precio",
        )
    )
    chart.add_trace(
        go.Scatter(x=enriched["timestamp"], y=enriched["ema_fast"], name="EMA rápida")
    )
    chart.add_trace(
        go.Scatter(x=enriched["timestamp"], y=enriched["ema_slow"], name="EMA lenta")
    )
    chart.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(7,11,18,0.72)",
        font={"color": "#cbd5e1"},
        legend={"orientation": "h", "y": 1.04, "x": 0},
        margin={"l": 10, "r": 10, "t": 45, "b": 10},
        xaxis_rangeslider_visible=False,
        height=520,
    )
    st.plotly_chart(chart, use_container_width=True)
