from __future__ import annotations

import pandas as pd
import streamlit as st

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.execution.execution_engine import (
    SANDBOX_ORDER_CONFIRMATION,
    SANDBOX_RESUME_CONFIRMATION,
    SandboxExecutionEngine,
)
from local_trading_assistant.execution.models import SandboxOrderRequest
from local_trading_assistant.exchange.sandbox_exchange import CcxtSandboxExchange
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import (
    ExchangeCredentials,
    SandboxCredentialStore,
)


def render_sandbox_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Sandbox / testnet")
    st.warning(
        "Esta sección usa únicamente el entorno de pruebas configurado. "
        "No admite permisos de retiro ni operaciones de producción."
    )
    store = SandboxCredentialStore(settings.sandbox.exchange_id)
    masked = store.masked_key()
    st.write(
        f"Exchange: **{settings.sandbox.exchange_id}** · "
        f"API guardada: **{masked or 'No'}**"
    )

    with st.expander("Credenciales sandbox"):
        with st.form("sandbox_credentials", clear_on_submit=True):
            api_key = st.text_input("API key de prueba", type="password")
            secret = st.text_input("Secret de prueba", type="password")
            password = st.text_input(
                "Passphrase (solo si el exchange la requiere)", type="password"
            )
            save = st.form_submit_button("Guardar en Windows Credential Manager")
        if save:
            if not api_key or not secret:
                st.error("API key y secret son obligatorios.")
            else:
                store.save(
                    ExchangeCredentials(
                        api_key=api_key,
                        secret=secret,
                        password=password or None,
                    )
                )
                st.success("Credenciales sandbox guardadas de forma segura.")
                st.rerun()
        if st.button("Eliminar credenciales sandbox"):
            store.delete()
            st.success("Credenciales eliminadas del administrador del sistema.")
            st.rerun()

    if not settings.sandbox.enabled:
        st.info(
            "Sandbox está desactivado. Para habilitar esta sección cambie "
            "`sandbox.enabled: false` a `true` en config/default_settings.yaml "
            "y reinicie. LIVE_TRADING permanece false."
        )
        return
    credentials = store.load()
    if credentials is None:
        st.error("Guarde primero credenciales creadas específicamente para testnet.")
        return

    engine, exchange = _connect(settings, session_factory, credentials)
    if engine is None:
        return
    try:
        state = engine.state()
        if state["halted"]:
            st.error(f"EJECUCIÓN SANDBOX DETENIDA: {state['reason']}")
        else:
            st.success("Motor sandbox habilitado y sin bloqueos locales.")

        controls = st.columns(3)
        if controls[0].button("Consultar balance sandbox", use_container_width=True):
            st.json(engine.fetch_balance())
        if controls[1].button("Reconciliar órdenes", use_container_width=True):
            result = engine.reconcile(settings.sandbox.symbol)
            if result["consistent"]:
                st.success(f"Reconciliación correcta: {result['checked']} órdenes.")
            else:
                st.error(result["reason"])
        if controls[2].button(
            "DETENER SANDBOX", type="primary", use_container_width=True
        ):
            engine.halt("Parada manual desde la interfaz.")
            st.rerun()

        resume_text = st.text_input(
            f"Para reanudar escriba: {SANDBOX_RESUME_CONFIRMATION}",
            key="sandbox_resume",
        )
        if st.button("Reanudar motor sandbox"):
            if engine.resume(resume_text):
                st.success("Motor sandbox reanudado.")
                st.rerun()
            else:
                st.error(
                    "No se puede reanudar: frase incorrecta o existen órdenes "
                    "con estado desconocido."
                )

        st.markdown("#### Orden limitada de prueba")
        with st.form("sandbox_order"):
            order_col1, order_col2, order_col3 = st.columns(3)
            side = order_col1.selectbox("Lado", ["BUY", "SELL"])
            amount = order_col2.number_input(
                "Cantidad", min_value=0.00000001, format="%.8f"
            )
            price = order_col3.number_input(
                "Precio límite", min_value=0.00000001, format="%.8f"
            )
            confirmation = st.text_input(
                f"Escriba: {SANDBOX_ORDER_CONFIRMATION}"
            )
            submit = st.form_submit_button("Enviar orden al sandbox")
        if submit:
            if confirmation != SANDBOX_ORDER_CONFIRMATION:
                st.error("Frase de confirmación incorrecta.")
            else:
                result = engine.submit_order(
                    SandboxOrderRequest(
                        symbol=settings.sandbox.symbol,
                        side=side,
                        amount=amount,
                        price=price,
                    )
                )
                st.json(result.model_dump())
                st.rerun()

        with st.form("sandbox_cancel"):
            cancel_id = st.text_input("Client order ID para cancelar")
            cancel = st.form_submit_button("Cancelar orden sandbox")
        if cancel:
            result = engine.cancel_order(cancel_id)
            st.json(result.model_dump())
            st.rerun()

        orders = engine.list_orders()
        st.markdown("#### Órdenes sandbox locales")
        st.dataframe(
            pd.DataFrame(orders) if orders else pd.DataFrame(),
            hide_index=True,
            use_container_width=True,
        )
    except Exception as exc:
        st.error(redact_secrets(exc, [credentials.api_key, credentials.secret]))
    finally:
        exchange.close()


def _connect(settings, session_factory, credentials):
    try:
        exchange = CcxtSandboxExchange(
            settings.sandbox.exchange_id, credentials
        )
        return (
            SandboxExecutionEngine(
                session_factory, exchange, settings.sandbox
            ),
            exchange,
        )
    except Exception as exc:
        st.error(
            redact_secrets(exc, [credentials.api_key, credentials.secret])
        )
        return None, None
