from __future__ import annotations

import streamlit as st

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.mt5.automatic_controller import (
    MT5_AUTOMATIC_RECOVERY_PHRASE,
    MT5_AUTOMATIC_UNLOCK_PHRASE,
    Mt5AutomaticController,
)
from local_trading_assistant.mt5.automatic_worker import run_armed_cycle
from local_trading_assistant.mt5.demo_broker import Mt5DemoBroker
from local_trading_assistant.mt5.execution_engine import (
    Mt5DemoExecutionEngine,
)
from local_trading_assistant.security import redact_secrets


def render_mt5_automatic_page(
    settings: AppSettings, session_factory
) -> None:
    st.subheader("Automático continuo · Axi MT5 DEMO")
    st.error(
        "Solo demo, BUY, una posición global y stop obligatorio. La cuenta real "
        "es rechazada. Un SELL analítico nunca crea una venta en corto."
    )
    controller = Mt5AutomaticController(session_factory, settings)
    state = controller.status()
    first, second, third, fourth = st.columns(4)
    first.metric("Armado", "SÍ" if state["armed"] else "NO")
    second.metric(
        "Worker", "ACTIVO" if state["worker_online"] else "SIN HEARTBEAT"
    )
    third.metric(
        "Ayuda humana",
        "REQUERIDA" if state["assistance_required"] else "NO",
    )
    fourth.metric(
        "Entradas hoy",
        f"{state['entries_today']}/{state['maximum_entries_per_day']}",
    )
    st.json(state)

    st.markdown("**Controles efectivos**")
    st.json(
        {
            "cuenta": "demo obligatoria",
            "capital_operativo_demo": settings.mt5.demo_operating_capital,
            "riesgo_máximo_inicial_usd": (
                settings.mt5.demo_operating_capital
                * settings.risk.risk_per_trade
                if settings.mt5.demo_operating_capital is not None
                else "depende de equity"
            ),
            "ejecución_real": settings.mt5_automatic.allow_real_trading,
            "símbolos": settings.professional.watchlist,
            "puntuación_mínima": settings.mt5_automatic.minimum_signal_score,
            "calidad_mínima": settings.mt5_automatic.minimum_quality_score,
            "intervalo_segundos": settings.mt5_automatic.scan_interval_seconds,
            "autorización_horas": (
                settings.mt5_automatic.unlock_timeout_minutes / 60
            ),
            "break_even_r": (
                settings.mt5_position_management.break_even_activation_r
            ),
            "trailing_atr": (
                settings.mt5_position_management.trailing_atr_multiple
            ),
            "cierre_senal_bajista": True,
            "entradas_en_corto": (
                settings.mt5_position_management.allow_short_entries
            ),
            "máximo_entradas_día": (
                settings.mt5_automatic.maximum_entries_per_day
            ),
            "posición_global_máxima": 1,
        }
    )

    if st.button(
        "PARADA DE EMERGENCIA AUTOMÁTICA MT5",
        type="primary",
        use_container_width=True,
    ):
        controller.emergency_stop(
            "Parada de emergencia activada manualmente desde la interfaz."
        )
        st.error("Automático MT5 detenido; requiere recuperación manual.")
        st.rerun()

    if state["assistance_required"]:
        st.error(state["reason"])
        st.markdown(
            """
Pasos de ayuda humana:

1. Abra Axi MT5 y confirme que continúa en `Axi-US50-Demo`.
2. Revise **Posiciones**, **Órdenes** e **Historial**.
3. Si existe un ticket dudoso, determine su estado final y reconcílielo.
4. No envíe una orden manual duplicada.
5. Cierre cualquier posición manual o externa que bloquee la cuenta.
6. El botón de restablecimiento concilia y reanuda ambos motores.
7. Active nuevamente con una frase nueva.
"""
        )
        recovery = st.text_input(
            f"Para restablecer escriba: {MT5_AUTOMATIC_RECOVERY_PHRASE}",
            key="mt5_auto_recovery",
        )
        if st.button("Restablecer automático MT5"):
            broker = Mt5DemoBroker(settings.mt5)
            try:
                broker.connect()
                execution = Mt5DemoExecutionEngine(
                    session_factory, broker, settings.mt5
                )
                result = controller.recover_reconciled(
                    recovery,
                    broker=broker,
                    execution=execution,
                )
                if result["recovered"]:
                    st.success(result["reason"])
                    st.rerun()
                else:
                    st.error(result["reason"])
            except Exception as exc:
                st.error(redact_secrets(exc))
            finally:
                broker.close()

    unlock = st.text_input(
        f"Para activar escriba: {MT5_AUTOMATIC_UNLOCK_PHRASE}",
        key="mt5_auto_unlock",
    )
    if st.button(
        "Activar automático MT5 DEMO",
        disabled=state["assistance_required"],
        use_container_width=True,
    ):
        result = controller.unlock(unlock)
        if result["armed"]:
            st.success(
                "Armado. El worker analizará únicamente nuevas velas cerradas."
            )
        else:
            st.error(result["reason"])
        st.rerun()

    if st.button(
        "Ejecutar un ciclo ahora",
        disabled=not state["armed"],
        use_container_width=True,
    ):
        try:
            with st.spinner("Escaneando y aplicando todos los controles…"):
                result = run_armed_cycle(settings, session_factory)
            st.json(result)
            st.rerun()
        except Exception as exc:
            controller.require_assistance(
                f"Error en ciclo manual: {redact_secrets(exc)}"
            )
            st.error(redact_secrets(exc))
            st.rerun()

    st.info(
        "Para operación continua mantenga MT5 abierto y ejecute "
        "`start_mt5_automatic_windows.bat`. La interfaz puede cerrarse, pero "
        "Windows y MT5 deben permanecer activos."
    )
