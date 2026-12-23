from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from local_trading_assistant.analysis.scanner import (
    Mt5ProfessionalScanner,
    ProfessionalScanReport,
)
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.strategies.indicators import (
    calculate_professional_indicators,
)


def render_professional_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Centro de análisis profesional MT5")
    st.warning(
        "Una puntuación alta representa confluencia técnica, no certeza ni "
        "asesoramiento financiero. SELL es análisis bajista; no habilita cortos."
    )
    st.caption(
        "Forex, metales, índices y cripto CFD · 15 minutos + confirmación de 1 hora"
    )
    if not settings.professional.enabled or not settings.mt5.enabled:
        st.info("Active MT5 y professional.enabled para ejecutar el escáner.")
        return
    if st.button(
        "Escanear watchlist con datos reales",
        type="primary",
        use_container_width=True,
    ):
        with st.spinner("Leyendo barras y calculando regímenes…"):
            try:
                st.session_state.professional_report = (
                    Mt5ProfessionalScanner(settings, session_factory).scan()
                )
            except Exception as exc:
                st.error(redact_secrets(exc))
                return

    report: ProfessionalScanReport | None = st.session_state.get(
        "professional_report"
    )
    if report is None:
        st.info("Pulse el botón para generar el primer análisis.")
        return
    if report.errors:
        with st.expander(f"Instrumentos con error ({len(report.errors)})"):
            st.json(report.errors)
    if not report.analyses:
        st.error("No fue posible analizar ningún instrumento.")
        return

    rows = [
        {
            "Símbolo": item.symbol,
            "Mercado": item.category,
            "Acción": item.action.value,
            "Régimen": item.regime.value,
            "Alcista": item.bullish_score,
            "Bajista": item.bearish_score,
            "Calidad": item.quality_score,
            "Confianza": item.confidence,
            "Precio": item.price,
            "Patrones": ", ".join(pattern.name for pattern in item.patterns) or "—",
            "Ejecutable": item.execution_eligible,
        }
        for item in report.analyses
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        use_container_width=True,
        column_config={
            "Confianza": st.column_config.ProgressColumn(
                min_value=0, max_value=1, format="percent"
            ),
            "Alcista": st.column_config.ProgressColumn(
                min_value=0, max_value=100, format="%.0f"
            ),
            "Bajista": st.column_config.ProgressColumn(
                min_value=0, max_value=100, format="%.0f"
            ),
            "Calidad": st.column_config.ProgressColumn(
                min_value=0, max_value=100, format="%.0f"
            ),
        },
    )

    symbol = st.selectbox(
        "Detalle del instrumento",
        [item.symbol for item in report.analyses],
    )
    analysis = next(item for item in report.analyses if item.symbol == symbol)
    if analysis.action.value == "BUY" and analysis.execution_eligible:
        st.success(
            f"POSIBLE COMPRA DEMO EN {analysis.symbol}. "
            "La señal aún debe superar saldo, tamaño, stop, spread y control de duplicados."
        )
        st.markdown(
            "**Qué hacer:** revise la propuesta calculada o permita que el modo "
            "automático demo la procese si está desbloqueado."
        )
    elif analysis.action.value == "SELL":
        st.error(
            f"SESGO BAJISTA EN {analysis.symbol}. NO ABRIR COMPRA. "
            "La aplicación no ejecuta posiciones cortas."
        )
        st.markdown(
            "**Qué hacer:** espere una nueva vela cerrada y una confirmación alcista."
        )
    else:
        st.info(
            f"NO OPERAR {analysis.symbol}. La confluencia actual no es suficiente."
        )
        st.markdown(
            "**Qué hacer:** no fuerce una entrada; espere el siguiente escaneo."
        )

    first, second, third, fourth = st.columns(4)
    first.metric("Acción", analysis.action.value)
    second.metric("Régimen", analysis.regime.value)
    third.metric("Calidad", f"{analysis.quality_score:.0f}/100")
    fourth.metric("Confianza", f"{analysis.confidence:.0%}")

    frame = calculate_professional_indicators(
        report.candles[symbol],
        settings.strategy.indicators,
        settings.professional,
    ).tail(120)
    figure = go.Figure(
        data=[
            go.Candlestick(
                x=frame["timestamp"],
                open=frame["open"],
                high=frame["high"],
                low=frame["low"],
                close=frame["close"],
                name=symbol,
            )
        ]
    )
    for column, label, color in (
        ("ema_fast", "EMA rápida", "#00BFFF"),
        ("ema_slow", "EMA lenta", "#FF8C00"),
        ("bollinger_upper", "Bollinger superior", "#888888"),
        ("bollinger_lower", "Bollinger inferior", "#888888"),
        ("support", "Soporte", "#2E8B57"),
        ("resistance", "Resistencia", "#B22222"),
    ):
        figure.add_trace(
            go.Scatter(
                x=frame["timestamp"],
                y=frame[column],
                mode="lines",
                name=label,
                line={"color": color, "width": 1},
            )
        )
    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(7,11,18,0.72)",
        font={"color": "#cbd5e1"},
        legend={"orientation": "h", "y": 1.04, "x": 0},
        height=560,
        xaxis_rangeslider_visible=False,
        margin={"l": 10, "r": 10, "t": 30, "b": 10},
    )
    st.plotly_chart(figure, use_container_width=True)

    st.markdown("**Patrones de velas detectados en la última barra cerrada**")
    if analysis.patterns:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Patrón": pattern.name,
                        "Dirección": (
                            "Alcista"
                            if pattern.direction == "BULLISH"
                            else "Bajista"
                        ),
                        "Fuerza": pattern.strength,
                        "Velas": pattern.bars,
                        "Interpretación": pattern.explanation,
                    }
                    for pattern in analysis.patterns
                ]
            ),
            hide_index=True,
            use_container_width=True,
            column_config={
                "Fuerza": st.column_config.ProgressColumn(
                    min_value=0, max_value=100, format="%.0f"
                )
            },
        )
    else:
        st.caption(
            "No hay un patrón geométrico válido en la última barra. "
            "Esto no es un error y no debe forzarse una operación."
        )

    with st.expander("Evidencia histórica de patrones por régimen"):
        if analysis.pattern_performance:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Patrón": item.pattern_name,
                            "Dirección": item.direction,
                            "Régimen": item.regime,
                            "Estado": item.status,
                            "Muestras": item.samples,
                            "Acierto neto": item.win_rate,
                            "Retorno neto promedio": item.average_net_return,
                            "Horizonte": item.horizon_bars,
                        }
                        for item in analysis.pattern_performance
                    ]
                ),
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Acierto neto": st.column_config.ProgressColumn(
                        min_value=0, max_value=1, format="percent"
                    ),
                    "Retorno neto promedio": st.column_config.NumberColumn(
                        format="percent"
                    ),
                },
            )
        else:
            st.caption(
                "Todavía no existen ocurrencias históricas con horizonte completo."
            )

    positive, warnings = st.columns(2)
    with positive:
        st.markdown("**Confluencias dominantes**")
        for reason in analysis.reasons:
            st.success(reason)
    with warnings:
        st.markdown("**Advertencias y vetos**")
        for warning in analysis.warnings:
            st.warning(warning)
    statistics, indicators = st.columns(2)
    statistics.dataframe(
        pd.DataFrame(
            [
                {"Estadística": key, "Valor": value}
                for key, value in analysis.statistics.items()
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )
    indicators.dataframe(
        pd.DataFrame(
            [
                {"Indicador": key, "Valor": value}
                for key, value in analysis.indicators.items()
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )
