from __future__ import annotations

import pandas as pd
import streamlit as st

from local_trading_assistant.assisted.service import AssistedTradingService
from local_trading_assistant.automatic.controller import (
    AUTOMATIC_RESET_PHRASE,
    AUTOMATIC_UNLOCK_PHRASE,
    AutomaticController,
)
from local_trading_assistant.automatic.readiness import ReadinessEvaluator
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.exchange.sandbox_exchange import CcxtSandboxExchange
from local_trading_assistant.execution.execution_engine import SandboxExecutionEngine
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import SandboxCredentialStore
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy


def render_automatic_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Modo automático — preparado para sandbox")
    st.error(
        "Bloqueado por defecto. No existe una ruta de ejecución de producción; "
        "este controlador solo puede operar contra el sandbox configurado."
    )
    readiness = ReadinessEvaluator(session_factory, settings).evaluate()
    readiness_frame = pd.DataFrame.from_records(
        [item.model_dump() for item in readiness.criteria]
    )
    st.dataframe(readiness_frame, hide_index=True, use_container_width=True)
    st.write("Preparación global:", "APROBADA" if readiness.ready else "NO APROBADA")

    gates = {
        "LIVE_TRADING": settings.live_trading,
        "automatic.enabled": settings.automatic.enabled,
        "sandbox.enabled": settings.sandbox.enabled,
        "assisted.enabled": settings.assisted.enabled,
        "tests_approved": settings.automatic.tests_approved,
        "environment": settings.automatic.environment,
    }
    st.json(gates)
    if not (
        settings.sandbox.enabled
        and settings.assisted.enabled
        and settings.automatic.enabled
    ):
        st.info(
            "Habilite explícitamente sandbox, assisted y automatic en YAML. "
            "Además, LIVE_TRADING debe cambiarse a true y todos los criterios "
            "de preparación deben aprobarse."
        )

    credentials = SandboxCredentialStore(settings.sandbox.exchange_id).load()
    if credentials is None:
        st.warning("No hay credenciales sandbox guardadas.")
        return
    exchange = None
    try:
        exchange = CcxtSandboxExchange(
            settings.sandbox.exchange_id, credentials
        )
        execution = SandboxExecutionEngine(
            session_factory, exchange, settings.sandbox
        )
        assisted = AssistedTradingService(
            session_factory, exchange, execution, settings
        )
        controller = AutomaticController(
            session_factory, assisted, execution, settings
        )
        state = controller.status()
        st.json(state)

        if st.button(
            "PARADA DE EMERGENCIA AUTOMÁTICA",
            type="primary",
            use_container_width=True,
        ):
            result = controller.emergency_stop()
            if result["uncertain"]:
                st.error(
                    "Sistema detenido con órdenes dudosas: "
                    + ", ".join(result["uncertain"])
                )
            else:
                st.success("Sistema automático detenido.")
            st.rerun()

        unlock_text = st.text_input(
            f"Para desbloquear escriba: {AUTOMATIC_UNLOCK_PHRASE}",
            key="automatic_unlock",
        )
        if st.button("Desbloquear modo automático"):
            result = controller.unlock(unlock_text, readiness)
            if result["unlocked"]:
                st.success("Modo automático armado exclusivamente para sandbox.")
            else:
                st.error(result["reason"])
            st.rerun()

        reset_text = st.text_input(
            f"Para limpiar emergencia escriba: {AUTOMATIC_RESET_PHRASE}",
            key="automatic_reset",
        )
        if st.button("Restablecer emergencia automática"):
            if controller.clear_emergency(reset_text):
                st.success("Emergencia restablecida; desbloquee de nuevo.")
                st.rerun()
            else:
                st.error(
                    "Frase incorrecta o el motor sandbox continúa detenido. "
                    "Reconcilie y reanude sandbox primero."
                )

        if st.button(
            "Ejecutar un ciclo automático sandbox",
            disabled=not state["armed"],
            use_container_width=True,
        ):
            with st.spinner("Analizando y aplicando todos los controles…"):
                data = MarketDataService(exchange)
                primary = data.download_candles(
                    settings.sandbox.symbol, "15m", settings.candle_limit
                )
                hourly = data.download_candles(
                    settings.sandbox.symbol, "1h", settings.candle_limit
                )
                signal = IndicatorStrategy(settings.strategy).evaluate(
                    primary, hourly
                )
                result = controller.run_cycle(signal, readiness)
                if result.status == "SUBMITTED":
                    st.success(f"Ciclo enviado al sandbox: {result.order_status}")
                else:
                    st.warning(f"Ciclo sin orden: {result.status} — {result.reason}")
                st.rerun()

        st.caption(
            "No hay proceso en segundo plano: cada ciclo se inicia explícitamente "
            "desde esta aplicación local y vuelve a evaluar todos los gates."
        )
    except Exception as exc:
        st.error(redact_secrets(exc, [credentials.api_key, credentials.secret]))
    finally:
        if exchange is not None:
            exchange.close()
