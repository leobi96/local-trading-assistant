from __future__ import annotations

import pandas as pd
import streamlit as st

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.execution.paper_broker import (
    REACTIVATE_CONFIRMATION,
    RESET_CONFIRMATION,
    PaperBroker,
)
from local_trading_assistant.risk.models import MarketConstraints


def render_trades_page(
    broker: PaperBroker,
    signal,
    market: dict,
    settings: AppSettings,
) -> None:
    st.subheader("Paper trading")
    price = market.get("last") or signal.observed_price
    snapshot = broker.account_snapshot(price)
    columns = st.columns(5)
    columns[0].metric("Capital total", f"${snapshot['total_capital']:,.2f}")
    columns[1].metric("Disponible", f"${snapshot['available_cash']:,.2f}")
    columns[2].metric("P/L del día", f"${snapshot['realized_pnl_today']:,.2f}")
    columns[3].metric("Pérdidas seguidas", snapshot["consecutive_losses"])
    columns[4].metric(
        "Emergencia", "ACTIVA" if snapshot["emergency_stop"] else "Inactiva"
    )
    if snapshot["locked_after_losses"]:
        st.error("Tres pérdidas consecutivas: nuevas entradas bloqueadas.")

    constraints = _constraints(market, settings)
    bid = market.get("bid")
    ask = market.get("ask")
    spread_rate = (
        (ask - bid) / ((ask + bid) / 2) if bid and ask and ask >= bid else 0
    )
    atr = signal.indicators.get("atr") or 0
    if atr > 0:
        preview = broker.preview_signal(
            signal,
            atr=atr,
            constraints=constraints,
            ask=ask,
            spread_rate=spread_rate,
            market_is_available=market.get("connected", False),
        )
        st.markdown("#### Propuesta actual")
        if preview.allowed:
            st.success(preview.reason)
            st.json(
                {
                    "entrada": preview.entry_price,
                    "cantidad": preview.quantity,
                    "stop_loss": preview.stop_loss,
                    "take_profit": preview.take_profit,
                    "riesgo_dólares": preview.risk_dollars,
                    "riesgo_porcentual": preview.risk_percentage,
                    "comisión_estimada": preview.estimated_fee,
                    "deslizamiento_estimado": preview.estimated_slippage,
                    "capital_restante": preview.remaining_cash,
                }
            )
        else:
            st.warning(preview.reason)
        if st.button(
            "Simular entrada",
            type="primary",
            disabled=not preview.allowed,
            use_container_width=True,
        ):
            result = broker.submit_signal(
                signal,
                atr=atr,
                constraints=constraints,
                bid=bid,
                ask=ask,
                spread_rate=spread_rate,
                market_is_available=market.get("connected", False),
            )
            if result.allowed:
                st.success("Orden simulada ejecutada y guardada.")
            else:
                st.warning(result.reason)
            st.rerun()

    position = snapshot["position"]
    if position:
        st.markdown("#### Posición abierta")
        st.json(position)
        if st.button("Actualizar stop y salidas con el precio actual"):
            result = broker.update_position(
                observed_price=price,
                bid=bid,
                opposite_signal=signal.action.value == "SELL",
            )
            if result and result.get("closed"):
                st.success(f"Posición cerrada: {result['reason']}")
            st.rerun()

    st.markdown("#### Controles")
    emergency_col, recovery_col = st.columns(2)
    if emergency_col.button(
        "PARADA DE EMERGENCIA",
        type="primary",
        use_container_width=True,
    ):
        broker.set_emergency_stop(True)
        broker.update_position(observed_price=price, bid=bid, emergency=True)
        st.rerun()
    if snapshot["emergency_stop"] and emergency_col.button(
        "Desactivar emergencia manualmente"
    ):
        broker.set_emergency_stop(False)
        st.rerun()

    recovery_text = recovery_col.text_input(
        f"Para reactivar tras pérdidas escriba: {REACTIVATE_CONFIRMATION}",
        key="paper_reactivate",
    )
    if recovery_col.button("Reactivar paper trading"):
        if broker.reactivate_after_losses(recovery_text):
            st.success("Paper trading reactivado.")
            st.rerun()
        else:
            st.error("Frase incorrecta.")

    with st.expander("Reiniciar cuenta simulada"):
        reset_capital = st.number_input(
            "Nuevo capital", min_value=10.0, value=settings.paper.initial_capital
        )
        reset_text = st.text_input(
            f"Escriba: {RESET_CONFIRMATION}", key="paper_reset"
        )
        if st.button("Confirmar reinicio de cuenta"):
            if broker.reset_account(reset_text, reset_capital):
                st.success("Cuenta paper reiniciada.")
                st.rerun()
            else:
                st.error("Frase de confirmación incorrecta.")

    history = broker.order_history()
    st.markdown("#### Historial de órdenes")
    st.dataframe(
        pd.DataFrame(history) if history else pd.DataFrame(),
        hide_index=True,
        use_container_width=True,
    )


def _constraints(market: dict, settings: AppSettings) -> MarketConstraints:
    return MarketConstraints(
        minimum_amount=market.get("minimum_amount")
        or settings.paper.default_minimum_amount,
        minimum_cost=market.get("minimum_cost")
        or settings.paper.default_minimum_cost,
        amount_precision=market.get("amount_precision")
        if market.get("amount_precision") is not None
        else settings.paper.default_amount_precision,
        price_precision=market.get("price_precision")
        if market.get("price_precision") is not None
        else settings.paper.default_price_precision,
    )
