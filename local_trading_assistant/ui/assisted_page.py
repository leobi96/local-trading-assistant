from __future__ import annotations

import pandas as pd
import streamlit as st

from local_trading_assistant.assisted.service import AssistedTradingService
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.exchange.sandbox_exchange import CcxtSandboxExchange
from local_trading_assistant.execution.execution_engine import SandboxExecutionEngine
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import SandboxCredentialStore
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy


def render_assisted_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Modo asistido — sandbox")
    st.warning(
        "Producción sigue deshabilitada. La confirmación envía únicamente una "
        "orden limitada al testnet configurado."
    )
    if not settings.assisted.enabled or not settings.sandbox.enabled:
        st.info(
            "Para usar este modo habilite `sandbox.enabled: true` y "
            "`assisted.enabled: true` en config/default_settings.yaml."
        )
        return
    store = SandboxCredentialStore(settings.sandbox.exchange_id)
    credentials = store.load()
    if credentials is None:
        st.error("Faltan credenciales sandbox en Windows Credential Manager.")
        return

    exchange = None
    try:
        exchange = CcxtSandboxExchange(
            settings.sandbox.exchange_id, credentials
        )
        execution = SandboxExecutionEngine(
            session_factory, exchange, settings.sandbox
        )
        service = AssistedTradingService(
            session_factory, exchange, execution, settings
        )
        state = execution.state()
        if state["halted"]:
            st.error(f"SISTEMA DETENIDO: {state['reason']}")
        else:
            st.success("Motor asistido listo para analizar el sandbox.")

        if st.button(
            "PARADA DE EMERGENCIA ASISTIDA",
            type="primary",
            use_container_width=True,
        ):
            result = execution.emergency_stop()
            if result["uncertain"]:
                st.error(
                    "Sistema detenido; algunas órdenes conservan estado dudoso: "
                    + ", ".join(result["uncertain"])
                )
            else:
                st.success("Sistema detenido y cancelaciones conocidas procesadas.")
            st.rerun()

        if st.button("Analizar mercado sandbox", use_container_width=True):
            with st.spinner("Descargando velas del mismo testnet…"):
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
                st.session_state.assisted_signal = signal

        signal = st.session_state.get("assisted_signal")
        if signal is not None:
            signal_cols = st.columns(4)
            signal_cols[0].metric("Señal", signal.action.value)
            signal_cols[1].metric("Puntuación", f"{signal.score:.0f}/100")
            signal_cols[2].metric("Precio observado", f"{signal.observed_price:,.4f}")
            signal_cols[3].metric("ATR", f"{signal.indicators.get('atr', 0):,.4f}")
            st.write("Razones a favor:", "; ".join(signal.reasons_for) or "Ninguna")
            st.write(
                "Razones en contra:", "; ".join(signal.reasons_against) or "Ninguna"
            )
            if st.button(
                "Preparar propuesta asistida",
                disabled=state["halted"],
                use_container_width=True,
            ):
                proposal = service.prepare(signal)
                st.session_state.assisted_proposal_id = proposal.id
                st.rerun()

        proposals = service.list_proposals()
        prepared = next(
            (item for item in proposals if item.status == "PREPARED"), None
        )
        if prepared:
            st.markdown("#### Propuesta pendiente")
            st.json(
                {
                    "id": prepared.id,
                    "estado": prepared.status,
                    "símbolo": prepared.symbol,
                    "lado": prepared.side,
                    "entrada_límite": prepared.entry_price,
                    "cantidad": prepared.quantity,
                    "stop_loss_definido": prepared.stop_loss,
                    "take_profit_definido": prepared.take_profit,
                    "riesgo_dólares": prepared.risk_dollars,
                    "riesgo_porcentual": prepared.risk_percentage,
                    "comisión_estimada": prepared.estimated_fee,
                    "deslizamiento_estimado": prepared.estimated_slippage,
                    "saldo_restante": prepared.remaining_cash,
                    "caduca": prepared.expires_at.isoformat(),
                    "motivo": prepared.reason,
                }
            )
            st.warning(
                "Stop y take profit forman parte del plan auditado. Esta confirmación "
                "envía la entrada limitada; no afirme que existen órdenes protectoras "
                "remotas hasta que el exchange confirme la entrada."
            )
            confirmation = st.text_input(
                f"Escriba exactamente: {prepared.confirmation_phrase}",
                key="assisted_confirmation",
            )
            confirm_col, cancel_col = st.columns(2)
            if confirm_col.button(
                "Confirmar y enviar al sandbox",
                type="primary",
                use_container_width=True,
            ):
                result = service.confirm(prepared.id, confirmation)
                if result.status == "SUBMITTED":
                    st.success(f"Orden sandbox enviada: {result.order_status}")
                else:
                    st.warning(f"Propuesta no enviada: {result.reason}")
                st.rerun()
            if cancel_col.button(
                "Cancelar propuesta", use_container_width=True
            ):
                service.cancel(prepared.id)
                st.rerun()

        if proposals:
            st.markdown("#### Auditoría de propuestas")
            frame = pd.DataFrame.from_records(
                [item.model_dump(mode="json") for item in proposals]
            )
            st.dataframe(frame, hide_index=True, use_container_width=True)
    except Exception as exc:
        st.error(redact_secrets(exc, [credentials.api_key, credentials.secret]))
    finally:
        if exchange is not None:
            exchange.close()
