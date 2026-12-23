from __future__ import annotations

import streamlit as st

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.mt5.assisted_service import Mt5DemoAssistedService
from local_trading_assistant.mt5.client import Mt5ReadOnlyClient
from local_trading_assistant.mt5.demo_broker import Mt5DemoBroker
from local_trading_assistant.mt5.execution_engine import (
    MT5_DEMO_RESUME_CONFIRMATION,
    Mt5DemoExecutionEngine,
)
from local_trading_assistant.mt5.diagnostic import (
    build_manual_demo_diagnostic_signal,
)
from local_trading_assistant.notifications.monitor import run_once
from local_trading_assistant.notifications.service import WindowsToastBackend
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.signals.technical_provider import (
    TechnicalIndicatorSignalProvider,
)
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy


def render_mt5_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Axi MT5 Demo · conexión de solo lectura")
    st.error(
        "Esta fase no contiene métodos para enviar, modificar o cancelar órdenes "
        "MT5. Las cuentas reales son rechazadas."
    )
    st.json(
        {
            "mt5.enabled": settings.mt5.enabled,
            "mt5.read_only": settings.mt5.read_only,
            "mt5.require_demo": settings.mt5.require_demo,
            "mt5.demo_execution_enabled": settings.mt5.demo_execution_enabled,
            "mt5.allow_real_trading": settings.mt5.allow_real_trading,
            "mt5.demo_operating_capital": (
                settings.mt5.demo_operating_capital
            ),
            "símbolo": settings.mt5.symbol,
            "notificaciones.enabled": settings.notifications.enabled,
            "puntuación mínima": settings.notifications.minimum_buy_score,
        }
    )
    if not settings.mt5.enabled:
        st.info(
            "Instale Axi MT5, inicie sesión en una cuenta demo y luego cambie "
            "`mt5.enabled` a `true` en config/default_settings.yaml."
        )
        return

    if st.button("Comprobar conexión MT5 demo", use_container_width=True):
        client = Mt5ReadOnlyClient(settings.mt5)
        try:
            snapshot = client.connect()
            ticker = client.fetch_ticker(settings.mt5.symbol)
            constraints = client.fetch_market_constraints(settings.mt5.symbol)
            st.success("Cuenta MT5 demo conectada en modo de solo lectura.")
            st.json(
                {
                    "terminal": snapshot.terminal_name,
                    "cuenta": snapshot.account.model_dump(),
                    "ticker": ticker,
                    "restricciones": constraints,
                }
            )
        except Exception as exc:
            st.error(redact_secrets(exc))
        finally:
            client.close()

    if st.button(
        "Analizar MT5 demo y evaluar notificación",
        use_container_width=True,
    ):
        try:
            signal, sent = run_once(settings, session_factory)
            st.write(
                {
                    "acción": signal.action.value,
                    "puntuación": signal.score,
                    "precio": signal.observed_price,
                    "notificación_enviada": sent,
                    "razones_a_favor": signal.reasons_for,
                    "razones_en_contra": signal.reasons_against,
                }
            )
            if sent:
                st.success("Notificación BUY enviada a Windows.")
            else:
                st.info(
                    "No se notificó: no era BUY, no alcanzó la puntuación, "
                    "estaba en cooldown o las notificaciones están desactivadas."
                )
        except Exception as exc:
            st.error(redact_secrets(exc))

    if st.button("Probar aviso de Windows"):
        try:
            WindowsToastBackend().send(
                "Local Trading Assistant · prueba",
                "Este aviso no es una señal y no puede crear una orden.",
                settings.notifications.review_url,
            )
            st.success("Aviso de prueba solicitado a Windows.")
        except Exception as exc:
            st.error(redact_secrets(exc))

    st.divider()
    st.subheader("Ejecución asistida MT5 demo")
    if not settings.mt5.demo_execution_enabled:
        st.info(
            "Permanece desactivada. Primero conecte una cuenta demo y luego cambie "
            "`mt5.demo_execution_enabled` a `true`."
        )
    else:
        broker = Mt5DemoBroker(settings.mt5)
        execution = Mt5DemoExecutionEngine(
            session_factory, broker, settings.mt5
        )
        state = execution.state()
        st.json(state)
        if st.button(
            "PARADA DE EMERGENCIA MT5",
            type="primary",
            use_container_width=True,
        ):
            execution.emergency_stop()
            st.error(
                "Nuevas órdenes bloqueadas. Revise manualmente cualquier "
                "posición en MT5."
            )
            st.rerun()
        resume_phrase = st.text_input(
            f"Para reanudar escriba: {MT5_DEMO_RESUME_CONFIRMATION}",
            key="mt5_resume",
        )
        if st.button("Reanudar MT5 demo"):
            if execution.resume(resume_phrase):
                st.success("Ejecución MT5 demo reanudada.")
                st.rerun()
            else:
                st.error(
                    "Frase incorrecta o existen órdenes con estado desconocido."
                )

        if st.button(
            "Preparar posible compra MT5 demo",
            disabled=state["halted"],
            use_container_width=True,
        ):
            try:
                broker.connect()
                data = MarketDataService(broker.reader)
                primary = data.download_candles(
                    settings.mt5.symbol, "15m", settings.candle_limit
                )
                hourly = data.download_candles(
                    settings.mt5.symbol, "1h", settings.candle_limit
                )
                signal = TechnicalIndicatorSignalProvider(
                    IndicatorStrategy(settings.strategy)
                ).get_signal(primary, hourly)
                service = Mt5DemoAssistedService(
                    session_factory, broker, execution, settings
                )
                proposal = service.prepare(signal)
                st.session_state.mt5_proposal_id = proposal.id
            except Exception as exc:
                st.error(redact_secrets(exc))
            finally:
                broker.close()

        st.warning(
            "La prueba técnica manual no es una señal de mercado. Solo valida "
            "la ruta demo con tamaño, stop, objetivo y confirmación."
        )
        if st.button(
            "Preparar prueba técnica única MT5 DEMO",
            disabled=state["halted"],
            use_container_width=True,
        ):
            try:
                broker.connect()
                data = MarketDataService(broker.reader)
                primary = data.download_candles(
                    settings.mt5.symbol, "15m", settings.candle_limit
                )
                hourly = data.download_candles(
                    settings.mt5.symbol, "1h", settings.candle_limit
                )
                observed = TechnicalIndicatorSignalProvider(
                    IndicatorStrategy(settings.strategy)
                ).get_signal(primary, hourly)
                diagnostic = build_manual_demo_diagnostic_signal(
                    observed,
                    minimum_score=settings.strategy.minimum_buy_score,
                )
                service = Mt5DemoAssistedService(
                    session_factory, broker, execution, settings
                )
                proposal = service.prepare(diagnostic)
                st.session_state.mt5_proposal_id = proposal.id
            except Exception as exc:
                st.error(redact_secrets(exc))
            finally:
                broker.close()

        proposal_id = st.session_state.get("mt5_proposal_id")
        if proposal_id:
            try:
                broker.connect()
                service = Mt5DemoAssistedService(
                    session_factory, broker, execution, settings
                )
                proposal = service.get(proposal_id)
                st.json(proposal.model_dump(mode="json"))
                if proposal.status == "PREPARED":
                    confirmation = st.text_input(
                        f"Escriba exactamente: {proposal.confirmation_phrase}",
                        key="mt5_confirmation",
                    )
                    if st.button(
                        "Confirmar compra en MT5 DEMO",
                        type="primary",
                        use_container_width=True,
                    ):
                        result = service.confirm(
                            proposal.id, confirmation
                        )
                        if result.status == "SUBMITTED":
                            st.success(
                                f"Orden demo enviada: {result.order_status}"
                            )
                        else:
                            st.error(
                                f"No se envió: {result.status} — {result.reason}"
                            )
                        st.rerun()
            except Exception as exc:
                st.error(redact_secrets(exc))
            finally:
                broker.close()

    alert_symbol = st.query_params.get("alert_symbol")
    if alert_symbol:
        st.warning(
            f"Abierto desde una alerta de {alert_symbol}. Actualice y revise la "
            "señal; abrir esta página nunca ejecuta una compra."
        )
