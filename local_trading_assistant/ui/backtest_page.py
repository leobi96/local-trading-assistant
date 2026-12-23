from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

import pandas as pd
import plotly.express as px
import streamlit as st

from local_trading_assistant.backtesting.backtest_engine import BacktestEngine
from local_trading_assistant.backtesting.data_loader import (
    HistoricalDataLoader,
    load_csv,
    resample_to_hourly,
)
from local_trading_assistant.backtesting.models import BacktestConfig, BacktestResult
from local_trading_assistant.backtesting.walk_forward import (
    run_walk_forward,
    split_dataset,
)
from local_trading_assistant.config.settings import AppSettings, IndicatorSettings
from local_trading_assistant.exchange.exchange_factory import create_public_exchange
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.storage.repositories import BacktestResultRepository


def render_backtest(
    settings: AppSettings, repository: BacktestResultRepository
) -> None:
    st.subheader("Backtesting")
    st.warning(
        "Un resultado histórico no garantiza ganancias futuras. Los costes se "
        "incluyen y las órdenes se simulan en la vela siguiente."
    )
    with st.form("backtest_form"):
        col1, col2, col3 = st.columns(3)
        symbol = col1.selectbox("Símbolo", settings.symbols, key="bt_symbol")
        timeframe = col2.selectbox("Temporalidad", settings.timeframes, key="bt_timeframe")
        source = col3.radio("Origen", ["Exchange", "CSV"], horizontal=True)
        start_date = col1.date_input(
            "Fecha inicial", value=(datetime.now().date() - timedelta(days=30))
        )
        end_date = col2.date_input("Fecha final", value=datetime.now().date())
        upload = st.file_uploader(
            "CSV con timestamp, open, high, low, close, volume",
            type=["csv"],
            disabled=source != "CSV",
        )
        capital = col1.number_input(
            "Capital inicial", min_value=1.0, value=settings.backtest.initial_capital
        )
        commission = col2.number_input(
            "Comisión (%)",
            min_value=0.0,
            max_value=5.0,
            value=settings.backtest.commission_rate * 100,
            step=0.01,
        )
        slippage = col3.number_input(
            "Deslizamiento (%)",
            min_value=0.0,
            max_value=5.0,
            value=settings.backtest.slippage_rate * 100,
            step=0.01,
        )
        threshold = col1.slider(
            "Puntuación mínima de compra",
            min_value=0,
            max_value=100,
            value=int(settings.strategy.minimum_buy_score),
        )
        exit_score = col2.slider(
            "Salida por puntuación igual o inferior",
            min_value=0,
            max_value=100,
            value=25,
        )
        run_walk = col3.checkbox("Validación walk-forward")
        with st.expander("Parámetros de indicadores"):
            p1, p2, p3, p4 = st.columns(4)
            ema_fast = p1.number_input(
                "EMA rápida", min_value=2, value=settings.strategy.indicators.ema_fast
            )
            ema_slow = p2.number_input(
                "EMA lenta", min_value=3, value=settings.strategy.indicators.ema_slow
            )
            rsi_period = p3.number_input(
                "RSI", min_value=2, value=settings.strategy.indicators.rsi_period
            )
            atr_period = p4.number_input(
                "ATR", min_value=2, value=settings.strategy.indicators.atr_period
            )
            macd_fast = p1.number_input(
                "MACD rápido",
                min_value=2,
                value=settings.strategy.indicators.macd_fast,
            )
            macd_slow = p2.number_input(
                "MACD lento",
                min_value=3,
                value=settings.strategy.indicators.macd_slow,
            )
            macd_signal = p3.number_input(
                "Señal MACD",
                min_value=2,
                value=settings.strategy.indicators.macd_signal,
            )
            volume_period = p4.number_input(
                "Promedio de volumen",
                min_value=2,
                value=settings.strategy.indicators.volume_period,
            )
        submitted = st.form_submit_button(
            "Ejecutar backtest", type="primary", use_container_width=True
        )

    if submitted:
        if source == "CSV" and upload is None:
            st.error("Seleccione un archivo CSV.")
            return
        with st.spinner("Ejecutando simulación causal…"):
            try:
                candles, higher = _load_data(
                    settings,
                    source,
                    upload.getvalue() if upload else None,
                    symbol,
                    timeframe,
                    start_date,
                    end_date,
                )
                config = BacktestConfig(
                    symbol=symbol,
                    timeframe=timeframe,
                    initial_capital=capital,
                    commission_rate=commission / 100,
                    slippage_rate=slippage / 100,
                    capital_fraction=settings.backtest.capital_fraction,
                    minimum_buy_score=threshold,
                    exit_score=exit_score,
                    indicator_parameters={
                        "ema_fast": int(ema_fast),
                        "ema_slow": int(ema_slow),
                        "rsi_period": int(rsi_period),
                        "macd_fast": int(macd_fast),
                        "macd_slow": int(macd_slow),
                        "macd_signal": int(macd_signal),
                        "atr_period": int(atr_period),
                        "volume_period": int(volume_period),
                    },
                )
                indicators = IndicatorSettings.model_validate(
                    {
                        "ema_fast": ema_fast,
                        "ema_slow": ema_slow,
                        "rsi_period": rsi_period,
                        "macd_fast": macd_fast,
                        "macd_slow": macd_slow,
                        "macd_signal": macd_signal,
                        "atr_period": atr_period,
                        "volume_period": volume_period,
                    }
                )
                strategy = settings.strategy.model_copy(
                    update={"indicators": indicators}
                )
                engine = BacktestEngine(strategy)
                result = engine.run(candles, higher, config)
                repository.save(result)
                split_results = _run_splits(
                    engine, candles, higher, config, settings
                )
                for split_result in split_results:
                    repository.save(split_result)
                st.session_state.backtest_result = result
                st.session_state.backtest_splits = split_results
                if run_walk:
                    development_window = max(60, int(len(candles) * 0.5))
                    validation_window = max(60, int(len(candles) * 0.15))
                    walk_results = run_walk_forward(
                        engine,
                        candles,
                        higher,
                        config,
                        development_window,
                        validation_window,
                    )
                    for walk_result in walk_results:
                        repository.save(walk_result)
                    st.session_state.walk_forward_results = walk_results
                else:
                    st.session_state.walk_forward_results = []
            except Exception as exc:
                st.error(
                    f"No fue posible completar el backtest: {redact_secrets(exc)}"
                )
                return

    result = st.session_state.get("backtest_result")
    if result:
        _render_result(result)
        _render_comparison(st.session_state.get("backtest_splits", []))
        _render_walk_forward(st.session_state.get("walk_forward_results", []))

    recent = repository.recent()
    if recent:
        st.markdown("#### Resultados guardados")
        st.dataframe(pd.DataFrame(recent), hide_index=True, use_container_width=True)


def _load_data(
    settings, source, content, symbol, timeframe, start_date, end_date
):
    if source == "CSV":
        candles = load_csv(content, symbol, timeframe)
        higher = candles if timeframe == "1h" else resample_to_hourly(candles)
        return candles, higher
    exchange = create_public_exchange(settings.exchange_id)
    try:
        loader = HistoricalDataLoader(exchange)
        start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        end = datetime.combine(end_date, time.max, tzinfo=timezone.utc)
        candles = loader.download(symbol, timeframe, start, end)
        higher = (
            candles
            if timeframe == "1h"
            else loader.download(symbol, "1h", start - timedelta(days=4), end)
        )
        return candles, higher
    finally:
        exchange.close()


def _run_splits(engine, candles, higher, config, settings):
    split = split_dataset(
        candles,
        settings.backtest.development_fraction,
        settings.backtest.validation_fraction,
    )
    results = []
    for name, frame in [
        ("development", split.development),
        ("validation", split.validation),
        ("out_of_sample", split.out_of_sample),
    ]:
        if len(frame) >= 60:
            results.append(engine.run(frame, higher, config, segment=name))
    return results


def _render_result(result: BacktestResult) -> None:
    metrics = result.metrics
    st.markdown("#### Resultado completo")
    columns = st.columns(5)
    columns[0].metric("Capital inicial", f"${metrics['initial_capital']:,.2f}")
    columns[1].metric("Capital final", f"${metrics['final_capital']:,.2f}")
    columns[2].metric("Resultado neto", f"${metrics['net_profit']:,.2f}")
    columns[3].metric("Operaciones", int(metrics["trade_count"]))
    columns[4].metric("Drawdown máximo", f"{metrics['maximum_drawdown']:.2%}")
    equity_figure = px.line(
        pd.DataFrame(result.equity_curve), x="timestamp", y="equity"
    )
    equity_figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(7,11,18,0.72)",
        font={"color": "#cbd5e1"},
        margin={"l": 10, "r": 10, "t": 30, "b": 10},
    )
    equity_figure.update_traces(line={"color": "#38bdf8", "width": 2})
    st.plotly_chart(equity_figure, use_container_width=True)
    st.dataframe(
        _trades_dataframe(result.trades),
        hide_index=True,
        use_container_width=True,
    )


def _trades_dataframe(trades) -> pd.DataFrame:
    """Convierte modelos Pydantic a columnas homogéneas compatibles con Arrow."""
    if not trades:
        return pd.DataFrame()
    rows = [
        trade.model_dump(mode="python")
        if hasattr(trade, "model_dump")
        else dict(trade)
        for trade in trades
    ]
    frame = pd.DataFrame.from_records(rows)
    for column in ("entry_time", "exit_time"):
        if column in frame:
            frame[column] = pd.to_datetime(frame[column], utc=True)
    return frame


def _render_comparison(results: list[BacktestResult]) -> None:
    if not results:
        return
    st.markdown("#### Desarrollo, validación y fuera de muestra")
    rows = [{"periodo": item.segment, **item.metrics} for item in results]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def _render_walk_forward(results: list[BacktestResult]) -> None:
    if not results:
        return
    st.markdown("#### Walk-forward")
    rows = [{"ventana": item.segment, **item.metrics} for item in results]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
