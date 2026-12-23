import streamlit as st

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.notifications.telegram import (
    TelegramNotificationService,
)
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.security_credentials import TelegramCredentialStore
from local_trading_assistant.storage.repositories import (
    MobileNotificationRepository,
)


def render_settings(settings: AppSettings, session_factory=None) -> None:
    if session_factory is not None:
        _render_telegram_settings(settings, session_factory)
    st.subheader("Configuración efectiva")
    st.json(
        {
            "exchange": settings.exchange_id,
            "symbols": settings.symbols,
            "timeframes": settings.timeframes,
            "candle_limit": settings.candle_limit,
            "host": settings.host,
            "live_trading": settings.live_trading,
            "strategy": settings.strategy.model_dump(),
            "backtest": settings.backtest.model_dump(),
            "risk": settings.risk.model_dump(),
            "paper": settings.paper.model_dump(),
            "sandbox": settings.sandbox.model_dump(),
            "assisted": settings.assisted.model_dump(),
            "automatic": settings.automatic.model_dump(),
            "mt5": settings.mt5.model_dump(),
            "notifications": settings.notifications.model_dump(),
            "professional": settings.professional.model_dump(),
            "mt5_automatic": settings.mt5_automatic.model_dump(),
        }
    )
    st.caption("Edite config/default_settings.yaml y reinicie para aplicar cambios.")


def _render_telegram_settings(settings: AppSettings, session_factory) -> None:
    st.subheader("Notificaciones móviles · Telegram")
    st.caption(
        "El token se guarda únicamente en Windows Credential Manager. "
        "Las notificaciones son informativas y nunca ejecutan órdenes."
    )
    store = TelegramCredentialStore()
    try:
        credentials = store.load()
        masked = store.masked_token()
    except Exception as exc:
        st.error(redact_secrets(exc))
        credentials = None
        masked = None

    col1, col2, col3 = st.columns(3)
    col1.metric("Integración", "HABILITADA" if settings.notifications.telegram_enabled else "DESACTIVADA")
    col2.metric("Token", masked or "NO GUARDADO")
    col3.metric(
        "Chat privado",
        _masked_chat(credentials.chat_id)
        if credentials and credentials.chat_id
        else "NO DETECTADO",
    )

    token = st.text_input(
        "Token entregado por @BotFather",
        type="password",
        key="telegram_token_input",
        help="No se guarda en YAML, SQLite ni registros.",
    )
    save_col, detect_col, test_col = st.columns(3)
    if save_col.button(
        "Guardar token seguro",
        use_container_width=True,
        disabled=not token.strip(),
    ):
        try:
            store.save_token(token)
            st.success(
                "Token guardado en Windows Credential Manager. Ahora pulse "
                "Start en su bot y detecte el chat."
            )
        except Exception as exc:
            st.error(redact_secrets(exc, [token]))

    if detect_col.button("Detectar mi chat", use_container_width=True):
        try:
            chat_id = TelegramNotificationService(
                session_factory, settings.notifications, credential_store=store
            ).discover_and_save_chat()
            st.success(f"Chat privado detectado: {_masked_chat(chat_id)}")
        except Exception as exc:
            known = store.load()
            st.error(
                redact_secrets(
                    exc, [known.token] if known is not None else []
                )
            )

    if test_col.button("Enviar notificación de prueba", use_container_width=True):
        try:
            result = TelegramNotificationService(
                session_factory, settings.notifications, credential_store=store
            ).queue_test()
            if result["sent"]:
                st.success("Notificación de prueba enviada al celular.")
            elif result["pending_credentials"]:
                st.warning(
                    "El aviso quedó pendiente. Guarde el token y detecte el chat."
                )
            else:
                st.warning(
                    "Telegram no confirmó el envío; se reintentará de forma segura."
                )
        except Exception as exc:
            known = store.load()
            st.error(
                redact_secrets(
                    exc, [known.token] if known is not None else []
                )
            )

    with st.expander("Estado de los avisos móviles"):
        recent = MobileNotificationRepository(session_factory).recent(10)
        if not recent:
            st.info("Todavía no existen avisos móviles.")
        else:
            st.dataframe(
                [
                    {
                        "fecha_utc": item["created_at"],
                        "evento": item["event_type"],
                        "estado": item["status"],
                        "intentos": item["attempts"],
                        "título": item["title"],
                    }
                    for item in recent
                ],
                hide_index=True,
                use_container_width=True,
            )

    with st.expander("Eliminar configuración de Telegram"):
        st.warning(
            "Esto elimina el token y el chat del almacén seguro. No afecta MT5."
        )
        if st.button("Eliminar credenciales de Telegram"):
            try:
                store.delete()
                st.success("Credenciales de Telegram eliminadas.")
            except Exception as exc:
                st.error(redact_secrets(exc))


def _masked_chat(chat_id: str) -> str:
    value = str(chat_id)
    if len(value) <= 4:
        return "****"
    return f"…{value[-4:]}"
