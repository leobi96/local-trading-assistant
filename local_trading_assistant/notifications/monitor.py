from __future__ import annotations

import logging
import time

from local_trading_assistant.analysis.professional_engine import (
    ProfessionalAnalysisEngine,
)
from local_trading_assistant.config.settings import get_settings
from local_trading_assistant.logging_config import configure_logging
from local_trading_assistant.market_data.data_service import MarketDataService
from local_trading_assistant.market_data.time_integrity import (
    select_closed_candles,
)
from local_trading_assistant.mt5.client import Mt5ReadOnlyClient
from local_trading_assistant.notifications.service import (
    SignalNotificationService,
    WindowsToastBackend,
)
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import SignalRepository

logger = logging.getLogger(__name__)


def run_once(settings, session_factory, backend=None):
    client = Mt5ReadOnlyClient(settings.mt5)
    try:
        client.connect()
        market_data = MarketDataService(client)
        ticker = client.fetch_ticker(settings.mt5.symbol)
        primary = select_closed_candles(
            market_data.download_candles(
                settings.mt5.symbol, "15m", settings.candle_limit
            ),
            "15m",
            maximum_age_seconds=(
                settings.strategy.maximum_data_age_seconds["15m"]
            ),
            future_tolerance_seconds=(
                settings.mt5.future_bar_tolerance_seconds
            ),
        )
        hourly = select_closed_candles(
            market_data.download_candles(
                settings.mt5.symbol, "1h", settings.candle_limit
            ),
            "1h",
            maximum_age_seconds=(
                settings.strategy.maximum_data_age_seconds["1h"]
            ),
            future_tolerance_seconds=(
                settings.mt5.future_bar_tolerance_seconds
            ),
        )
        spread = (ticker["ask"] - ticker["bid"]) / (
            (ticker["ask"] + ticker["bid"]) / 2
        )
        category = next(
            (
                name
                for name, symbols in settings.professional.watchlist.items()
                if settings.mt5.symbol in symbols
            ),
            "sin_clasificar",
        )
        analysis = ProfessionalAnalysisEngine(settings).evaluate(
            primary,
            hourly,
            category=category,
            spread_rate=spread,
        )
        signal = ProfessionalAnalysisEngine.to_signal(analysis)
        SignalRepository(session_factory).save(signal)
        sent = SignalNotificationService(
            session_factory,
            settings.notifications,
            backend or WindowsToastBackend(),
        ).notify_buy_signal(signal)
        return signal, sent
    finally:
        client.close()


def main() -> None:
    configure_logging()
    settings = get_settings()
    if not settings.mt5.enabled or not settings.notifications.enabled:
        raise SystemExit(
            "Active mt5.enabled y notifications.enabled para iniciar el monitor."
        )
    engine = create_database_engine(
        settings.database.url, settings.database.echo
    )
    initialize_database(engine)
    session_factory = create_session_factory(engine)
    logger.info("Monitor MT5 demo iniciado en modo de solo lectura.")
    try:
        while True:
            try:
                signal, sent = run_once(settings, session_factory)
                logger.info(
                    "Señal MT5 %s con puntuación %.0f; notificación=%s",
                    signal.action.value,
                    signal.score,
                    sent,
                )
            except Exception:
                logger.exception("El ciclo de notificación MT5 falló.")
            time.sleep(settings.mt5.poll_seconds)
    except KeyboardInterrupt:
        logger.info("Monitor MT5 detenido por el usuario.")


if __name__ == "__main__":
    main()
