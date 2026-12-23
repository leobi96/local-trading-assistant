from __future__ import annotations

import logging

import streamlit as st

from local_trading_assistant.config.settings import get_settings
from local_trading_assistant.core.exceptions import TradingAssistantError
from local_trading_assistant.exchange.exchange_factory import create_public_exchange
from local_trading_assistant.execution.paper_broker import PaperBroker
from local_trading_assistant.logging_config import configure_logging
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.signals.technical_provider import (
    TechnicalIndicatorSignalProvider,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import (
    BacktestResultRepository,
    CandleRepository,
    SignalRepository,
)
from local_trading_assistant.strategies.indicator_strategy import IndicatorStrategy
from local_trading_assistant.ui.backtest_page import render_backtest
from local_trading_assistant.ui.assisted_page import render_assisted_page
from local_trading_assistant.ui.automatic_page import render_automatic_page
from local_trading_assistant.ui.dashboard import render_dashboard
from local_trading_assistant.ui.settings_page import render_settings
from local_trading_assistant.ui.signals_page import render_signal
from local_trading_assistant.ui.sandbox_page import render_sandbox_page
from local_trading_assistant.ui.trades_page import render_trades_page
from local_trading_assistant.ui.mt5_page import render_mt5_page
from local_trading_assistant.ui.professional_page import render_professional_page
from local_trading_assistant.ui.mt5_automatic_page import (
    render_mt5_automatic_page,
)
from local_trading_assistant.ui.easy_mode_page import render_easy_mode_page
from local_trading_assistant.ui.theme import apply_dark_theme

st.set_page_config(page_title="Local Trading Assistant", page_icon="📊", layout="wide")
apply_dark_theme()
configure_logging()
logger = logging.getLogger(__name__)


@st.cache_resource
def application_resources():
    settings = get_settings()
    engine = create_database_engine(settings.database.url, settings.database.echo)
    initialize_database(engine)
    factory = create_session_factory(engine)
    return (
        settings,
        CandleRepository(factory),
        SignalRepository(factory),
        BacktestResultRepository(factory),
        PaperBroker(factory, settings.paper, settings.risk),
        factory,
    )


def load_observation(symbol: str, timeframe: str):
    settings, candle_repository, signal_repository, _, _, _ = application_resources()
    exchange = create_public_exchange(settings.exchange_id)
    try:
        service = MarketDataService(exchange)
        primary = service.download_candles(symbol, timeframe, settings.candle_limit)
        higher = (
            primary
            if timeframe == "1h"
            else service.download_candles(symbol, "1h", settings.candle_limit)
        )
        candle_repository.upsert_frame(settings.exchange_id, primary)
        if timeframe != "1h":
            candle_repository.upsert_frame(settings.exchange_id, higher)
        provider = TechnicalIndicatorSignalProvider(IndicatorStrategy(settings.strategy))
        signal = provider.get_signal(primary, higher)
        signal_repository.save(signal)
        market = {"connected": True}
        try:
            market.update(exchange.fetch_ticker(symbol))
            market.update(exchange.fetch_market_constraints(symbol))
        except TradingAssistantError:
            market["connected"] = False
        logger.info("Señal %s calculada para %s", signal.action.value, symbol)
        return signal, primary, market
    finally:
        exchange.close()


def main() -> None:
    (
        settings,
        _,
        _,
        backtest_repository,
        paper_broker,
        session_factory,
    ) = application_resources()
    st.title(settings.app_name)
    st.caption(
        "Fase 29 · Validación cronológica fuera de muestra MT5 demo"
    )
    with st.sidebar:
        st.header("Mercado")
        mode = st.selectbox(
            "Modo",
            ["paper", "observer", "assisted", "automatic"],
            index=["paper", "observer", "assisted", "automatic"].index(
                settings.mode
            ),
            format_func=lambda value: (
                "Paper trading"
                if value == "paper"
                else (
                    "Asistido sandbox"
                    if value == "assisted"
                    else (
                        "Automático sandbox"
                        if value == "automatic"
                        else "Observador"
                    )
                )
            ),
        )
        symbol = st.selectbox("Símbolo", settings.symbols)
        timeframe = st.selectbox("Temporalidad", settings.timeframes)
        refresh = st.button("Actualizar datos", type="primary", use_container_width=True)
        sections = [
            "Modo Fácil",
            "Panel principal",
            "Señales",
            "Operaciones",
            "Backtesting",
            "Sandbox",
            "Asistido",
            "Automático",
            "MT5 Demo",
            "Análisis profesional",
            "Automático MT5",
            "Configuración",
        ]
        requested_section = st.query_params.get("section")
        page = st.radio(
            "Sección",
            sections,
            index=(
                sections.index(requested_section)
                if requested_section in sections
                else 0
            ),
        )

    if page == "Modo Fácil":
        render_easy_mode_page(settings, session_factory)
        return
    if page == "Backtesting":
        render_backtest(settings, backtest_repository)
        return
    if page == "Sandbox":
        render_sandbox_page(settings, session_factory)
        return
    if page == "Asistido":
        render_assisted_page(settings, session_factory)
        return
    if page == "Automático":
        render_automatic_page(settings, session_factory)
        return
    if page == "MT5 Demo":
        render_mt5_page(settings, session_factory)
        return
    if page == "Análisis profesional":
        render_professional_page(settings, session_factory)
        return
    if page == "Automático MT5":
        render_mt5_automatic_page(settings, session_factory)
        return

    if "observation" not in st.session_state or refresh:
        with st.spinner("Descargando datos públicos del exchange…"):
            try:
                st.session_state.observation = load_observation(symbol, timeframe)
                st.session_state.selection = (symbol, timeframe)
            except TradingAssistantError as exc:
                logger.error("Operación de mercado bloqueada: %s", exc)
                st.error(redact_secrets(exc))
                return
            except Exception as exc:
                logger.exception("Error inesperado al observar el mercado")
                st.error(
                    "Ocurrió un error inesperado. Revise el registro local; no se realizó "
                    "ninguna operación."
                )
                return

    if st.session_state.get("selection") != (symbol, timeframe):
        st.info("Pulse «Actualizar datos» para aplicar el nuevo mercado seleccionado.")
    signal, candles, market = st.session_state.observation
    if page == "Panel principal":
        snapshot = (
            paper_broker.account_snapshot(
                market.get("last") or signal.observed_price
            )
            if mode == "paper"
            else None
        )
        render_dashboard(
            signal,
            candles,
            settings.strategy.indicators,
            mode=mode,
            paper_snapshot=snapshot,
            connected=market.get("connected", False),
        )
    elif page == "Señales":
        render_signal(signal)
    elif page == "Operaciones":
        if mode == "paper":
            render_trades_page(paper_broker, signal, market, settings)
        elif mode == "assisted":
            st.info("Use la sección «Asistido» para preparar y confirmar propuestas.")
        elif mode == "automatic":
            st.info("Use la sección «Automático» para revisar gates y ciclos.")
        else:
            st.info("El modo observador no crea operaciones.")
    else:
        render_settings(settings, session_factory)


if __name__ == "__main__":
    main()
