from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from local_trading_assistant.analysis.scanner import (
    Mt5ProfessionalScanner,
    ProfessionalScanReport,
)
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.mt5.automatic_controller import (
    MT5_AUTOMATIC_UNLOCK_PHRASE,
    Mt5AutomaticController,
)
from local_trading_assistant.mt5.position_manager import (
    Mt5DemoPositionManager,
)
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.storage.repositories import (
    Mt5BearishShadowOpportunityRepository,
    Mt5CycleEventRepository,
    Mt5OpportunityFunnelRepository,
    Mt5OpportunityValidationSnapshotRepository,
    Mt5ShadowOpportunityRepository,
    Mt5StagedLongSetupRepository,
)


@st.fragment(run_every="5s")
def _render_live_worker_panel(
    settings: AppSettings, session_factory
) -> None:
    controller = Mt5AutomaticController(session_factory, settings)
    position_manager = Mt5DemoPositionManager(session_factory, settings)
    events = Mt5CycleEventRepository(session_factory)
    shadow_repository = Mt5ShadowOpportunityRepository(session_factory)
    bearish_repository = Mt5BearishShadowOpportunityRepository(
        session_factory
    )
    staged_repository = Mt5StagedLongSetupRepository(session_factory)
    funnel_repository = Mt5OpportunityFunnelRepository(session_factory)
    validation_repository = Mt5OpportunityValidationSnapshotRepository(
        session_factory
    )
    state = controller.status()
    managed_position = position_manager.active_state()

    if state["assistance_required"] or state["emergency_stop"]:
        st.error("🔴 DETENIDO · Se requiere revisión humana antes de continuar.")
    elif not state["worker_online"]:
        st.error("🔴 WORKER DESCONECTADO · No active el automático.")
    elif not state["armed"]:
        st.warning(
            "🟡 LISTO PERO BLOQUEADO · Puede analizar; no enviará órdenes."
        )
    else:
        st.success(
            "🟢 AUTOMÁTICO DEMO ACTIVO · Controles de riesgo habilitados."
        )

    first, second, third, fourth, fifth = st.columns(5)
    first.metric("Cuenta permitida", "DEMO")
    second.metric(
        "Worker", "EN LÍNEA" if state["worker_online"] else "APAGADO"
    )
    third.metric("Automático", "ACTIVO" if state["armed"] else "BLOQUEADO")
    fourth.metric(
        "Entradas hoy",
        f"{state['entries_today']}/{state['maximum_entries_per_day']}",
    )
    operating_capital = settings.mt5.demo_operating_capital
    fifth.metric(
        "Capital de prueba",
        f"${operating_capital:,.2f}"
        if operating_capital is not None
        else "SALDO DEMO",
    )
    if operating_capital is not None:
        st.caption(
            f"Riesgo inicial máximo por operación: "
            f"USD {operating_capital * settings.risk.risk_per_trade:,.2f} · "
            f"exposición máxima: "
            f"USD {operating_capital * settings.mt5.maximum_notional_fraction:,.2f} · "
            f"autorización: "
            f"{settings.mt5_automatic.unlock_timeout_minutes / 60:g} horas."
        )
    if managed_position:
        st.info(
            f"Posición gestionada: {managed_position['symbol']} · "
            f"entrada {managed_position['entry_price']:g} · "
            f"stop {managed_position['current_stop']:g} · "
            f"estado {managed_position['status']}."
        )
        if managed_position["break_even_activated"]:
            st.success(
                "Break-even activado: el stop ya no permite la pérdida inicial."
            )

    _render_realized_pnl(events, settings.timezone)
    _render_worker_health(events, state)
    latest = events.latest()
    st.markdown("### Actividad automática en vivo")
    st.caption(
        "Esta sección se actualiza sola cada 5 segundos. "
        "El worker inicia un nuevo ciclo aproximadamente cada 60 segundos."
    )
    if latest is None:
        st.info("Esperando el primer ciclo registrado del worker.")
        return

    completed = _as_utc(latest["completed_at"])
    now = datetime.now(timezone.utc)
    age_seconds = max(0, int((now - completed).total_seconds()))
    remaining = max(
        0, settings.mt5_automatic.scan_interval_seconds - age_seconds
    )
    local_time = completed.astimezone(ZoneInfo(settings.timezone))
    st.markdown(
        f"**Ciclo #{latest['id']} confirmado a las "
        f"{local_time:%H:%M:%S}**"
    )
    st.progress(
        min(
            1.0,
            age_seconds
            / max(settings.mt5_automatic.scan_interval_seconds, 1),
        ),
        text=(
            f"Último ciclo: {local_time:%Y-%m-%d %H:%M:%S} · "
            f"próxima revisión aproximada en {remaining} s"
        ),
    )
    action = latest["action"]
    message = (
        f"{_action_label(action)}"
        + (f" · {latest['symbol']}" if latest["symbol"] else "")
    )
    if action in {
        "SUBMITTED",
        "STOP_RAISED",
        "LONG_CLOSED",
        "POSITION_CLOSED_REMOTE",
    }:
        st.success(message)
    elif action in {
        "ERROR",
        "ASSISTANCE_REQUIRED",
        "AUTHORIZATION_EXPIRED",
        "BLOCKED",
        "STOP_REJECTED",
        "CLOSE_REJECTED",
    }:
        st.error(message)
    elif action == "CONNECTION_RECOVERED":
        st.success(message)
    else:
        st.warning(message)
    st.write(latest["reason"])

    details = latest.get("details") or {}
    st.caption(
        f"Instrumentos evaluados: {details.get('evaluated_instruments', 0)} · "
        f"errores de lectura excluidos: {details.get('read_errors', 0)}"
    )
    _render_market_universe(details)
    read_error_details = details.get("read_error_details") or {}
    if read_error_details:
        st.warning(
            f"{len(read_error_details)} instrumentos fueron excluidos de este "
            "ciclo. No generaron señales ni órdenes."
        )
        with st.expander("Ver instrumentos excluidos y motivo"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Símbolo": symbol, "Motivo": reason}
                        for symbol, reason in sorted(
                            read_error_details.items()
                        )
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )
    time_integrity = details.get("time_integrity") or {}
    if time_integrity:
        offset_hours = time_integrity.get("server_offset_hours")
        time_columns = st.columns(3)
        time_columns[0].metric(
            "Hora MT5",
            (
                "SINCRONIZADA"
                if time_integrity.get("status") == "SYNCHRONIZED"
                else "BLOQUEADA"
            ),
        )
        time_columns[1].metric(
            "Desfase detectado",
            (
                f"UTC{offset_hours:+g} h"
                if offset_hours is not None
                else "DESCONOCIDO"
            ),
        )
        latest_closed = time_integrity.get(
            "latest_closed_candle_utc"
        )
        time_columns[2].metric(
            "Última vela cerrada",
            (
                _format_utc_clock(latest_closed, settings.timezone)
                if latest_closed
                else "SIN DATOS"
            ),
        )
        st.caption(
            "Las barras del servidor se convierten a UTC antes de analizarse. "
            "Una hora futura o datos atrasados bloquean la señal."
        )
    _render_opportunity_funnel(
        details,
        funnel_repository,
        settings.timezone,
    )
    _render_staged_setup_panel(
        details,
        staged_repository,
        settings,
    )
    _render_window_comparison(details)
    _render_shadow_panel(
        details,
        shadow_repository,
        settings.timezone,
    )
    _render_opportunity_evidence(details)
    _render_opportunity_validation(details, validation_repository)
    _render_bearish_shadow_panel(
        details,
        bearish_repository,
        settings.timezone,
    )
    _render_execution_universe(details)
    capital_rows = details.get("capital_eligibility") or []
    capital_by_symbol = {
        item["symbol"]: item for item in capital_rows
    }
    if capital_rows:
        affordable = [
            item for item in capital_rows if item["affordable"]
        ]
        best_affordable = details.get("best_affordable_analysis") or {}
        capital_columns = st.columns(3)
        capital_columns[0].metric(
            "Mercados compatibles",
            f"{len(affordable)}/{len(capital_rows)}",
        )
        capital_columns[1].metric(
            "Exposición máxima",
            f"${capital_rows[0]['maximum_notional']:,.2f}",
        )
        capital_columns[2].metric(
            "Mejor compatible",
            best_affordable.get("symbol") or "NINGUNO",
        )
        st.caption(
            "La compatibilidad solo valida capital y lote mínimo. "
            "La señal, el spread, el stop y el riesgo todavía deben aprobarse."
        )
        with st.expander("Ver compatibilidad de los 17 mercados"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Símbolo": item["symbol"],
                            "Estado": (
                                "COMPATIBLE"
                                if item["affordable"]
                                else "SOLO OBSERVACIÓN"
                            ),
                            "Lote mínimo": item["minimum_volume"],
                            "Exposición mínima": item["minimum_notional"],
                            "Capital requerido": item["required_capital"],
                        }
                        for item in sorted(
                            capital_rows,
                            key=lambda row: (
                                not row["affordable"],
                                row["minimum_notional"],
                            ),
                        )
                    ]
                ),
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Exposición mínima": st.column_config.NumberColumn(
                        format="$%.2f"
                    ),
                    "Capital requerido": st.column_config.NumberColumn(
                        format="$%.2f"
                    ),
                },
            )
    raw_best = details.get("best_analysis")
    if raw_best:
        columns = st.columns(4)
        directional = (
            raw_best["bearish_score"]
            if raw_best["action"] == SignalAction.SELL.value
            else raw_best["bullish_score"]
        )
        columns[0].metric("Mejor símbolo", raw_best["symbol"])
        columns[1].metric("Puntuación", f"{directional:.0f}/100")
        columns[2].metric(
            "Calidad", f"{raw_best['quality_score']:.0f}/100"
        )
        columns[3].metric(
            "Decisión",
            _capital_aware_decision(
                raw_best,
                capital_by_symbol.get(raw_best["symbol"]),
                settings.mt5_automatic.minimum_signal_score,
            ),
        )
        for reason in raw_best.get("reasons", [])[:3]:
            st.success(reason)
        for warning in raw_best.get("warnings", [])[:2]:
            st.warning(warning)
        multi = raw_best.get("multi_timeframe")
        if multi:
            st.markdown("**Lectura multitemporal**")
            mtf_columns = st.columns(5)
            mtf_columns[0].metric("D1/H4 zona", multi["zone_bias"])
            mtf_columns[1].metric(
                "D1/H4 sesgo", multi["higher_timeframe_bias"]
            )
            mtf_columns[2].metric("H1 estructura", multi["hourly_structure"])
            mtf_columns[3].metric(
                "M15 confirma",
                "SÍ" if multi["fifteen_minute_confirmation"] else "NO",
            )
            mtf_columns[4].metric(
                "M5 entrada", "SÍ" if multi["five_minute_entry"] else "NO"
            )
            if multi["long_ready"]:
                st.success("Secuencia D1/H4 → H1 → M15 → M5 alineada.")
            else:
                st.warning("La secuencia multitemporal aún no está alineada.")

    history = events.recent(10)
    with st.expander("Últimos 10 ciclos automáticos"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Hora": _as_utc(item["completed_at"])
                        .astimezone(ZoneInfo(settings.timezone))
                        .strftime("%H:%M:%S"),
                        "Resultado": _action_label(item["action"]),
                        "Símbolo": item["symbol"] or "—",
                        "Motivo": item["reason"],
                    }
                    for item in history
                ]
            ),
            hide_index=True,
            use_container_width=True,
            )


def _render_realized_pnl(
    repository: Mt5CycleEventRepository,
    timezone_name: str,
) -> None:
    summary = repository.realized_pnl_summary()
    trades = repository.closed_trades(limit=20)
    st.markdown("### Resultado demo realizado")
    columns = st.columns(4)
    columns[0].metric(
        "Operaciones cerradas", summary["closed_trades"]
    )
    columns[1].metric("Ganadoras", summary["wins"])
    columns[2].metric("Perdedoras", summary["losses"])
    columns[3].metric(
        "Resultado neto",
        f"${summary['realized_profit']:,.2f}",
    )
    st.caption(
        "Resultado confirmado por el historial de cierres MT5; no incluye "
        "posiciones aún abiertas."
    )
    if trades:
        with st.expander("Ver cierres y ganancias/pérdidas por ticket"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Hora": _as_utc(item["closed_at"])
                            .astimezone(ZoneInfo(timezone_name))
                            .strftime("%m-%d %H:%M"),
                            "Ticket": item["ticket"],
                            "Símbolo": item["symbol"],
                            "Entrada": item["entry_price"],
                            "Salida": item["exit_price"],
                            "Volumen": item["volume"],
                            "Resultado": item["realized_profit"],
                        }
                        for item in trades
                    ]
                ),
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Resultado": st.column_config.NumberColumn(
                        format="$%.2f"
                    ),
                },
            )


def _render_worker_health(
    repository: Mt5CycleEventRepository,
    state: dict,
) -> None:
    health = repository.health_summary(hours=24)
    st.markdown("### Salud operativa · últimas 24 horas")
    columns = st.columns(4)
    columns[0].metric("Ciclos", health["cycles"])
    columns[1].metric("No detenidos", health["active_cycles"])
    columns[2].metric("Detenidos", health["stopped_cycles"])
    columns[3].metric("Con error", health["error_cycles"])
    if state["assistance_required"] or state["emergency_stop"]:
        st.error(
            "El worker está detenido ahora; esto no significa simplemente "
            "que el mercado esté sin señal."
        )
    elif state["armed"] and state["worker_online"]:
        st.success(
            "El worker está evaluando. Un resultado HOLD significa que sí "
            "analizó, pero no encontró una entrada aprobada."
        )


def _render_window_comparison(details: dict) -> None:
    comparison = details.get("staged_window_comparison") or {}
    if not comparison or not comparison.get("enabled"):
        return
    with st.expander("Laboratorio M15: ventana actual vs alternativa"):
        if comparison.get("status") == "ERROR":
            st.error(
                "La comparación falló de forma aislada. La ventana real no "
                "cambió."
            )
            return
        columns = st.columns(4)
        columns[0].metric(
            f"Activa ({comparison['baseline_window_bars']} velas)",
            comparison.get("baseline_triggered", 0),
        )
        columns[1].metric(
            f"Alternativa ({comparison['comparison_window_bars']} velas)",
            comparison.get("comparison_triggered", 0),
        )
        columns[2].metric(
            "Activaciones extra", comparison.get("extra_triggers", 0)
        )
        columns[3].metric(
            "Casos resueltos", comparison.get("resolved", 0)
        )
        st.caption(
            "Comparación observacional. No amplía la ventana de ejecución "
            "hasta contar con evidencia suficiente y revisar su resultado neto."
        )


def _render_opportunity_funnel(
    details: dict,
    repository: Mt5OpportunityFunnelRepository,
    timezone_name: str,
) -> None:
    funnel = details.get("opportunity_funnel") or {}
    if not funnel or not funnel.get("enabled"):
        return
    st.markdown("### Embudo de oportunidades · hoy")
    if funnel.get("status") == "ERROR":
        st.error(
            "El informe del embudo falló sin modificar la ejecución demo."
        )
        return
    availability = funnel.get("availability") or []
    statuses = {
        name: sum(item["status"] == name for item in availability)
        for name in ("OPEN", "CLOSED", "STALE", "ERROR")
    }
    columns = st.columns(4)
    columns[0].metric("Mercados abiertos", statuses["OPEN"])
    columns[1].metric("Cerrados", statuses["CLOSED"])
    columns[2].metric("Datos atrasados", statuses["STALE"])
    columns[3].metric("Con error", statuses["ERROR"])
    reached = funnel.get("reached") or {}
    labels = [
        ("Datos", "MARKET_LIVE"),
        ("Capital", "CAPITAL_COMPATIBLE"),
        ("Puntuación", "SCORE_READY"),
        ("D1/H4/H1", "TOP_DOWN_CONTEXT"),
        ("M15", "M15_CONFIRMED"),
        ("M5", "M5_TRIGGERED"),
        ("Riesgo", "RISK_APPROVED"),
        ("Orden", "ORDER_SUBMITTED"),
    ]
    for offset in (0, 4):
        stage_columns = st.columns(4)
        for column, (label, key) in zip(
            stage_columns, labels[offset : offset + 4]
        ):
            column.metric(label, reached.get(key, 0))
    st.caption(
        f"{funnel.get('unique_opportunities', 0)} oportunidades únicas por "
        "vela cerrada. Una misma señal repetida cada minuto no se cuenta de "
        "nuevo."
    )
    if funnel.get("low_coverage"):
        st.warning(
            "Cobertura baja: varios mercados están cerrados o sin datos "
            "recientes. El worker continúa en línea con los símbolos válidos."
        )
    blockers = funnel.get("blocked_by") or {}
    if blockers:
        st.markdown("**Principales motivos de descarte**")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Motivo": _funnel_blocker_label(reason),
                        "Oportunidades": count,
                    }
                    for reason, count in list(blockers.items())[:8]
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    with st.expander("Ver disponibilidad de todos los mercados"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Símbolo": item["symbol"],
                        "Categoría": item["category"],
                        "Estado": {
                            "OPEN": "ABIERTO",
                            "CLOSED": "CERRADO",
                            "STALE": "DATOS ATRASADOS",
                            "ERROR": "ERROR",
                        }.get(item["status"], item["status"]),
                        "Motivo": item["reason"],
                    }
                    for item in availability
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    recent = repository.recent(20)
    if recent:
        with st.expander("Ver oportunidades únicas recientes"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Hora": _as_utc(item["signal_timestamp"])
                            .astimezone(ZoneInfo(timezone_name))
                            .strftime("%m-%d %H:%M"),
                            "Símbolo": item["symbol"],
                            "Etapa máxima": item["stage"],
                            "Bloqueo": ", ".join(
                                _funnel_blocker_label(value)
                                for value in item["blockers"]
                            ),
                        }
                        for item in recent
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )


def _funnel_blocker_label(value: str) -> str:
    return {
        "CAPITAL_INCOMPATIBLE": "Capital/lote incompatible",
        "BEARISH_OR_NO_EDGE": "Sesgo bajista o sin ventaja",
        "SCORE_OR_QUALITY": "Puntuación o calidad insuficiente",
        "TOP_DOWN_CONTEXT": "Contexto D1/H4/H1",
        "M15_CONFIRMATION": "Falta confirmación M15",
        "M5_TRIGGER": "Falta disparo M5",
        "RISK_ENGINE": "Motor de riesgo",
        "POSITION_ALREADY_OPEN": "Ya existe una posición",
        "DAILY_LIMIT": "Límite diario",
        "AUTOMATION_LOCKED": "Automático bloqueado",
        "AWAITING_RISK_REVIEW": "Pendiente de revisión de riesgo",
    }.get(value, value)


def _render_market_universe(details: dict) -> None:
    universe = details.get("market_universe") or {}
    if not universe:
        return
    st.markdown("### Mercados adaptados al capital")
    columns = st.columns(4)
    columns[0].metric("Candidatos", universe.get("candidate_count", 0))
    columns[1].metric("Compatibles", universe.get("compatible_count", 0))
    columns[2].metric("Analizados ahora", universe.get("selected_count", 0))
    columns[3].metric(
        "Exposición máxima",
        f"${float(universe.get('maximum_notional') or 0):,.2f}",
    )
    selected = universe.get("selection") or []
    if selected:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Símbolo": item["symbol"],
                        "Grupo": item["category"],
                        "Spread": f"{item['spread_rate'] * 100:.3f}%",
                        "Mínimo": f"${item['minimum_notional']:,.2f}",
                    }
                    for item in selected
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    rejected = universe.get("rejected") or {}
    if rejected:
        with st.expander("Ver mercados fuera del ciclo y motivo"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"Símbolo": symbol, "Motivo": reason}
                        for symbol, reason in sorted(rejected.items())
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )
    st.caption(
        "La rotación se recalcula con precios reales. Ser compatible solo "
        "habilita el análisis: no garantiza una orden ni elimina el riesgo."
    )


def _render_execution_universe(details: dict) -> None:
    universe = details.get("execution_universe") or {}
    if not universe or not universe.get("enabled"):
        return
    rows = universe.get("rows") or []
    if not rows:
        return
    st.markdown("### Universo dinámico para el capital actual")
    columns = st.columns(3)
    columns[0].metric(
        "Compatibles", len(universe.get("compatible_symbols") or [])
    )
    columns[1].metric(
        "Evidencia positiva",
        len(universe.get("validated_positive_symbols") or []),
    )
    columns[2].metric("Mejor prioridad", rows[0]["symbol"])
    st.caption(
        "La prioridad combina lote compatible y evidencia neta en sombra. "
        "Solo ordena candidatos; todos los controles de riesgo siguen activos."
    )
    with st.expander("Ver ranking dinámico"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Símbolo": item["symbol"],
                        "Estado": {
                            "VERIFIED_POSITIVE": "VALIDADO POSITIVO",
                            "PROMISING": "PROMETEDOR",
                            "UNPROVEN": "SIN MUESTRA",
                            "CAUTION": "PRECAUCIÓN",
                            "NOT_COMPATIBLE": "NO COMPATIBLE",
                        }.get(item["status"], item["status"]),
                        "Muestras": item["samples"],
                        "Acierto": item["favorable_rate"],
                        "Retorno neto medio": item[
                            "average_net_return"
                        ],
                        "Profit factor": item["profit_factor"],
                    }
                    for item in rows
                ]
            ),
            hide_index=True,
            use_container_width=True,
            column_config={
                "Acierto": st.column_config.NumberColumn(
                    format="percent"
                ),
                "Retorno neto medio": st.column_config.NumberColumn(
                    format="percent"
                ),
            },
        )


def _render_bearish_shadow_panel(
    details: dict,
    repository: Mt5BearishShadowOpportunityRepository,
    timezone_name: str,
) -> None:
    shadow = details.get("bearish_shadow") or {}
    if not shadow or not shadow.get("enabled"):
        return
    st.markdown("### Laboratorio bajista · sin ventas en corto")
    if shadow.get("status") == "ERROR":
        st.error(
            "El laboratorio bajista falló, pero no habilitó ninguna orden."
        )
        return
    columns = st.columns(4)
    columns[0].metric("En seguimiento", shadow.get("pending", 0))
    columns[1].metric("Evaluadas", shadow.get("resolved", 0))
    favorable_rate = shadow.get("favorable_rate")
    columns[2].metric(
        "Acierto hipotético",
        f"{favorable_rate:.0%}"
        if favorable_rate is not None
        else "SIN MUESTRA",
    )
    average_return = shadow.get("average_net_return")
    columns[3].metric(
        "Retorno neto medio",
        f"{average_return:.2%}"
        if average_return is not None
        else "SIN MUESTRA",
    )
    st.warning(
        "Solo mide qué habría ocurrido con un movimiento bajista. El bot "
        "continúa sin cortos, sin apalancamiento y sin órdenes SELL de entrada."
    )
    recent = repository.recent(10)
    if recent:
        with st.expander("Ver observaciones bajistas"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Hora": _as_utc(item["signal_timestamp"])
                            .astimezone(ZoneInfo(timezone_name))
                            .strftime("%m-%d %H:%M"),
                            "Símbolo": item["symbol"],
                            "Estado": item["status"],
                            "Puntuación": item["bearish_score"],
                            "Resultado neto": item["net_return"],
                        }
                        for item in recent
                    ]
                ),
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Resultado neto": st.column_config.NumberColumn(
                        format="percent"
                    ),
                },
            )


def _render_staged_setup_panel(
    details: dict,
    repository: Mt5StagedLongSetupRepository,
    settings: AppSettings,
) -> None:
    staged = details.get("staged_setup") or {}
    if not staged or not staged.get("enabled"):
        return
    st.markdown("### Secuencia operativa por etapas")
    if staged.get("status") == "ERROR":
        st.error(
            "La secuencia persistente falló de forma segura y no habilitó "
            "ninguna compra."
        )
        return
    columns = st.columns(4)
    columns[0].metric("Oportunidades armadas", staged.get("armed", 0))
    columns[1].metric(
        "Activaciones acumuladas", staged.get("triggered", 0)
    )
    columns[2].metric(
        "Ventana M15",
        f"{staged.get('confirmation_valid_bars', 0)} velas",
    )
    columns[3].metric(
        "Puntuación exigida",
        f"{settings.mt5_automatic.minimum_signal_score:.0f}/100",
    )
    active = staged.get("active_setups") or []
    if active:
        st.success(
            "M15 ya confirmó: el bot está esperando una entrada M5 válida "
            "sin exigir otra confirmación M15 simultánea."
        )
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Símbolo": item["symbol"],
                        "Confirmación M15": _format_utc_clock(
                            item["confirmation_timestamp"],
                            settings.timezone,
                        ),
                        "Vence": _format_utc_clock(
                            item["expires_at"],
                            settings.timezone,
                        ),
                        "Estado": "ESPERANDO M5",
                    }
                    for item in active
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption(
            "Esperando que D1/H4 y H1 sean favorables y que una vela M15 "
            "confirme. Después M5 tendrá una ventana temporal para entrar."
        )
    recent = repository.recent(10)
    if recent:
        with st.expander("Historial de secuencias por etapas"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Símbolo": item["symbol"],
                            "Confirmación": _as_utc(
                                item["confirmation_timestamp"]
                            )
                            .astimezone(ZoneInfo(settings.timezone))
                            .strftime("%m-%d %H:%M"),
                            "Estado": {
                                "ARMED": "ESPERANDO M5",
                                "TRIGGERED": "M5 ACTIVÓ ENTRADA",
                                "EXPIRED": "VENCIÓ",
                                "CANCELLED": "CANCELADA",
                            }.get(item["status"], item["status"]),
                            "Motivo": item["cancel_reason"] or "—",
                        }
                        for item in recent
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )
    st.caption(
        "Una activación M5 todavía pasa por capital, spread, stop, tamaño, "
        "órdenes duplicadas y emergencia. No habilita ventas en corto."
    )


def _render_shadow_panel(
    details: dict,
    repository: Mt5ShadowOpportunityRepository,
    timezone_name: str,
) -> None:
    shadow = details.get("shadow_evaluation") or {}
    if not shadow or not shadow.get("enabled"):
        return
    st.markdown("### Laboratorio en sombra")
    if shadow.get("status") == "ERROR":
        st.error(
            "La medición en sombra falló en este ciclo. La ejecución demo no "
            "cambió y el error quedó registrado."
        )
        return
    columns = st.columns(4)
    columns[0].metric("En seguimiento", shadow.get("pending", 0))
    columns[1].metric("Ya evaluadas", shadow.get("resolved", 0))
    favorable_rate = shadow.get("favorable_rate")
    columns[2].metric(
        "Acierto hipotético",
        (
            f"{favorable_rate:.0%}"
            if favorable_rate is not None
            else "SIN MUESTRA"
        ),
    )
    average_return = shadow.get("average_net_return")
    columns[3].metric(
        "Retorno neto medio",
        (
            f"{average_return:.2%}"
            if average_return is not None
            else "SIN MUESTRA"
        ),
    )
    st.caption(
        f"Observa pre-señales rechazadas durante "
        f"{shadow.get('horizon_bars', 0)} velas cerradas y descuenta costes "
        "estimados. No abre operaciones ni modifica los filtros."
    )
    if not shadow.get("minimum_sample_reached"):
        st.warning(
            "Muestra insuficiente: no se recomendará calibrar reglas hasta "
            f"resolver al menos "
            f"{shadow.get('minimum_resolved_samples', 30)} oportunidades "
            "en sombra."
        )
    recent = repository.recent(10)
    if recent:
        with st.expander("Ver oportunidades medidas en sombra"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Hora": _as_utc(item["signal_timestamp"])
                            .astimezone(ZoneInfo(timezone_name))
                            .strftime("%m-%d %H:%M"),
                            "Símbolo": item["symbol"],
                            "Estado": (
                                "EVALUADA"
                                if item["status"] == "RESOLVED"
                                else "ESPERANDO"
                            ),
                            "Puntuación": item["bullish_score"],
                            "Resultado neto": item["net_return"],
                            "Bloqueo": "; ".join(item["blockers"][:2]),
                        }
                        for item in recent
                    ]
                ),
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Resultado neto": st.column_config.NumberColumn(
                        format="percent"
                    ),
                },
            )


def _render_opportunity_evidence(details: dict) -> None:
    shadow = details.get("shadow_evaluation") or {}
    evidence = shadow.get("opportunity_evidence") or {}
    if not evidence or not evidence.get("enabled"):
        return
    st.markdown("### Evidencia segmentada · Fase 28")
    if evidence.get("status") == "ERROR":
        st.error(
            "El informe segmentado falló de forma aislada. El análisis y la "
            "ejecución demo conservaron sus reglas."
        )
        return
    overall = evidence.get("overall") or {}
    columns = st.columns(4)
    columns[0].metric("Muestras resueltas", overall.get("samples", 0))
    favorable_rate = overall.get("favorable_rate")
    columns[1].metric(
        "Acierto neto",
        f"{favorable_rate:.1%}" if favorable_rate is not None else "SIN MUESTRA",
    )
    average_return = overall.get("average_net_return")
    columns[2].metric(
        "Retorno neto medio",
        f"{average_return:.3%}" if average_return is not None else "SIN MUESTRA",
    )
    profit_factor = overall.get("profit_factor")
    columns[3].metric(
        "Profit factor",
        f"{profit_factor:.2f}" if profit_factor is not None else "N/D",
    )
    low = overall.get("favorable_rate_low")
    high = overall.get("favorable_rate_high")
    if low is not None and high is not None:
        st.caption(
            f"Intervalo de confianza del acierto: {low:.1%}–{high:.1%}. "
            "Los retornos mostrados ya descuentan el coste estimado."
        )
    if not evidence.get("calibration_review_ready"):
        st.warning(
            "Todavía no existe muestra suficiente para recomendar ajustes: "
            f"se requieren {evidence.get('minimum_total_samples', 50)} "
            "resultados resueltos."
        )
    else:
        st.info(
            "La muestra total permite una revisión humana, pero no autoriza "
            "cambios automáticos ni elimina controles de riesgo."
        )
    st.caption(
        f"Ventana observada: {evidence.get('lookback_days', 0)} días · "
        "solo velas posteriores cerradas · calibración automática desactivada."
    )
    tables = (
        ("Por símbolo", evidence.get("by_symbol") or []),
        ("Por ventana UTC", evidence.get("by_session") or []),
        ("Por bloqueo principal", evidence.get("by_primary_blocker") or []),
    )
    export_frames = []
    for title, rows in tables:
        if not rows:
            continue
        frame = _opportunity_evidence_frame(rows)
        export = frame.copy()
        export.insert(0, "Dimensión", title)
        export_frames.append(export)
        with st.expander(title, expanded=title == "Por símbolo"):
            st.dataframe(frame, hide_index=True, use_container_width=True)
    if export_frames:
        export_frame = pd.concat(export_frames, ignore_index=True)
        st.download_button(
            "Descargar evidencia CSV",
            data=export_frame.to_csv(index=False).encode("utf-8-sig"),
            file_name="mt5_fase_28_evidencia.csv",
            mime="text/csv",
            use_container_width=True,
            key="download_phase_28_evidence",
        )


def _opportunity_evidence_frame(rows: list[dict]) -> pd.DataFrame:
    status_labels = {
        "INSUFFICIENT": "MUESTRA INSUFICIENTE",
        "POSITIVE_TENDENCY": "TENDENCIA POSITIVA",
        "NEGATIVE_TENDENCY": "TENDENCIA NEGATIVA",
        "MIXED": "MIXTA",
    }
    return pd.DataFrame(
        [
            {
                "Grupo": item["group"],
                "Muestras": item["samples"],
                "Acierto neto": item["favorable_rate"],
                "Retorno neto medio": item["average_net_return"],
                "Profit factor": item["profit_factor"],
                "Estado": status_labels.get(
                    item["evidence_status"], item["evidence_status"]
                ),
            }
            for item in rows
        ]
    )


def _render_opportunity_validation(
    details: dict,
    repository: Mt5OpportunityValidationSnapshotRepository,
) -> None:
    shadow = details.get("shadow_evaluation") or {}
    metadata = shadow.get("opportunity_validation") or {}
    if not metadata or not metadata.get("enabled"):
        return
    st.markdown("### Validación fuera de muestra · Fase 29")
    if metadata.get("status") == "ERROR":
        st.error(
            "La validación cronológica falló de forma aislada. No cambió "
            "ninguna regla de ejecución."
        )
        return
    snapshot = repository.latest()
    if snapshot is None:
        st.info("Esperando el primer resumen persistido de Fase 29.")
        return
    payload = snapshot.get("payload") or {}
    counts = payload.get("classification_counts") or {}
    columns = st.columns(4)
    columns[0].metric("Muestras", payload.get("source_samples", 0))
    columns[1].metric(
        "Validadas fuera de muestra",
        counts.get("VALIDATED_OUT_OF_SAMPLE", 0),
    )
    columns[2].metric("Prometedoras", counts.get("PROMISING", 0))
    columns[3].metric("Rechazadas", counts.get("REJECTED", 0))
    overall_status = payload.get("overall_status")
    if overall_status == "HAS_VALIDATED_CANDIDATES":
        st.warning(
            "Existen combinaciones validadas estadísticamente, pero siguen "
            "siendo observacionales y no modifican el automático."
        )
    elif overall_status == "PROMISING_ONLY":
        st.info(
            "Hay combinaciones prometedoras, pero ninguna supera todavía "
            "todos los controles fuera de muestra."
        )
    elif overall_status == "NO_VALIDATED_EDGE":
        st.warning(
            "Ninguna combinación ha demostrado una ventaja robusta fuera "
            "de muestra. No se recomienda cambiar la estrategia."
        )
    else:
        st.info("La muestra por combinación todavía es insuficiente.")
    split = payload.get("split") or {}
    split_columns = st.columns(3)
    for column, (name, label) in zip(
        split_columns,
        (
            ("development", "Desarrollo"),
            ("validation", "Validación"),
            ("out_of_sample", "Fuera de muestra"),
        ),
    ):
        segment = split.get(name) or {}
        column.metric(label, segment.get("samples", 0))
    st.caption(
        "Cortes cronológicos comunes, tres pruebas walk-forward y costes "
        "1.0×, 1.5× y 2.0×. La selección nunca utiliza datos futuros para "
        "preparar órdenes."
    )
    combinations = payload.get("combinations") or []
    if not combinations:
        return
    status_priority = {
        "VALIDATED_OUT_OF_SAMPLE": 0,
        "PROMISING": 1,
        "REJECTED": 2,
        "INSUFFICIENT": 3,
    }
    rows = sorted(
        combinations,
        key=lambda item: (
            status_priority.get(item.get("status"), 9),
            -int(item.get("samples", 0)),
        ),
    )
    frame = _opportunity_validation_frame(rows)
    with st.expander("Ver validación por símbolo y sesión", expanded=True):
        st.dataframe(frame, hide_index=True, use_container_width=True)
    st.download_button(
        "Descargar validación Fase 29 CSV",
        data=frame.to_csv(index=False).encode("utf-8-sig"),
        file_name="mt5_fase_29_validacion_fuera_muestra.csv",
        mime="text/csv",
        use_container_width=True,
        key="download_phase_29_validation",
    )
    st.caption(
        "La calibración automática, los cortos, el apalancamiento y la cuenta "
        "real permanecen desactivados."
    )


def _opportunity_validation_frame(rows: list[dict]) -> pd.DataFrame:
    labels = {
        "VALIDATED_OUT_OF_SAMPLE": "VALIDADA FUERA DE MUESTRA",
        "PROMISING": "PROMETEDORA",
        "REJECTED": "RECHAZADA",
        "INSUFFICIENT": "INSUFICIENTE",
    }
    output = []
    for item in rows:
        out_of_sample = item.get("out_of_sample") or {}
        adverse = (
            (item.get("out_of_sample_stress") or {}).get("adverse") or {}
        )
        walk_forward = item.get("walk_forward") or {}
        output.append(
            {
                "Símbolo": item.get("symbol"),
                "Sesión UTC": item.get("session"),
                "Estado": labels.get(item.get("status"), item.get("status")),
                "Muestras": item.get("samples"),
                "OOS retorno neto": out_of_sample.get("average_net_return"),
                "OOS profit factor": out_of_sample.get("profit_factor"),
                "OOS retorno coste 1.5×": adverse.get(
                    "average_net_return"
                ),
                "Walk-forward": walk_forward.get("pass_rate"),
                "Motivo": " ".join(item.get("reasons") or []),
            }
        )
    return pd.DataFrame(output)


def render_easy_mode_page(settings: AppSettings, session_factory) -> None:
    st.subheader("Modo Fácil · MT5 demo")
    st.caption(
        "Una sola vista para saber si debe esperar, revisar una compra demo "
        "o pedir ayuda. No habilita cuentas reales ni ventas en corto."
    )
    controller = Mt5AutomaticController(session_factory, settings)
    state = controller.status()
    _render_live_worker_panel(settings, session_factory)

    if st.button(
        "PARADA DE EMERGENCIA",
        type="primary",
        use_container_width=True,
    ):
        controller.emergency_stop(
            "Parada de emergencia desde Modo Fácil."
        )
        st.rerun()

    if state["assistance_required"]:
        st.error(state["reason"])
        st.markdown(
            """
**Ayuda humana:**

1. Abra Axi MT5 y confirme `Axi-US50-Demo`.
2. Revise Posiciones, Órdenes e Historial.
3. Determine el estado final de cualquier ticket dudoso.
4. No envíe otra orden.
5. Use **Automático MT5** para reconciliar y restablecer.
"""
        )
        st.link_button(
            "Abrir recuperación avanzada",
            "http://127.0.0.1:8501/?section=Autom%C3%A1tico%20MT5",
            use_container_width=True,
        )

    with st.expander("Activar automático demo", expanded=False):
        st.warning(
            "Active únicamente después de confirmar que MT5 muestra una cuenta demo."
        )
        phrase = st.text_input(
            f"Escriba exactamente: {MT5_AUTOMATIC_UNLOCK_PHRASE}",
            key="easy_mode_unlock",
        )
        if st.button(
            "ACTIVAR AUTOMÁTICO MT5 DEMO",
            disabled=state["assistance_required"],
            use_container_width=True,
        ):
            result = controller.unlock(phrase)
            if result["armed"]:
                st.success("Automático demo activado.")
            else:
                st.error(result["reason"])
            st.rerun()

    if st.button(
        "ANÁLISIS MANUAL DETALLADO (OPCIONAL)",
        type="primary",
        use_container_width=True,
    ):
        try:
            with st.spinner(
                "Leyendo barras cerradas y comprobando evidencia histórica…"
            ):
                report = Mt5ProfessionalScanner(
                    settings, session_factory
                ).scan()
            st.session_state.easy_mode_report = report
            st.session_state.professional_report = report
        except Exception as exc:
            st.error(redact_secrets(exc))

    report: ProfessionalScanReport | None = st.session_state.get(
        "easy_mode_report"
    )
    if report is None:
        st.info(
            "La actividad automática aparece arriba sin recargar la página. "
            "El botón opcional genera un análisis manual más detallado y no "
            "crea ninguna orden."
        )
        _operating_steps(state)
        return
    if not report.analyses:
        st.error("No se pudo analizar ningún instrumento. No operar.")
        if report.errors:
            st.json(
                {
                    symbol: redact_secrets(message)
                    for symbol, message in report.errors.items()
                }
            )
        return

    best = report.analyses[0]
    if best.action == SignalAction.BUY:
        st.success(
            f"🟢 MEJOR OPORTUNIDAD: POSIBLE COMPRA DEMO EN {best.symbol}"
        )
        instruction = (
            "El worker automático aplicará saldo, stop, tamaño, spread y "
            "duplicados antes de cualquier envío."
            if state["armed"]
            else "El análisis es favorable, pero el automático está bloqueado."
        )
    elif best.action == SignalAction.SELL:
        st.error(
            f"🔴 SESGO BAJISTA EN {best.symbol} · NO ABRIR COMPRA"
        )
        instruction = (
            "SELL es informativo. Los cortos continúan completamente prohibidos."
        )
    else:
        st.warning(f"🟡 ESPERAR · NO OPERAR {best.symbol}")
        instruction = "No existe ventaja suficiente. Espere otra vela cerrada."
    st.markdown(f"**Qué hacer:** {instruction}")

    one, two, three, four = st.columns(4)
    directional = (
        best.bullish_score
        if best.action != SignalAction.SELL
        else best.bearish_score
    )
    one.metric("Puntuación", f"{directional:.0f}/100")
    two.metric("Calidad", f"{best.quality_score:.0f}/100")
    three.metric("Confianza", f"{best.confidence:.0%}")
    four.metric("Régimen", best.regime.value)

    st.markdown("**Explicación corta**")
    for reason in best.reasons[:4]:
        st.success(reason)
    for warning in best.warnings[:4]:
        st.warning(warning)

    current_codes = {item.code for item in best.patterns}
    evidence = [
        item
        for item in best.pattern_performance
        if item.pattern_code in current_codes
        and item.regime == best.regime.value
    ]
    st.markdown("**Evidencia de los patrones actuales**")
    if evidence:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Patrón": item.pattern_name,
                        "Estado": _status_label(item.status),
                        "Muestras": item.samples,
                        "Acierto neto": item.win_rate,
                        "Retorno neto promedio": item.average_net_return,
                        "Horizonte": f"{item.horizon_bars} barras",
                    }
                    for item in evidence
                ]
            ),
            hide_index=True,
            use_container_width=True,
            column_config={
                "Acierto neto": st.column_config.ProgressColumn(
                    min_value=0, max_value=1, format="percent"
                ),
                "Retorno neto promedio": st.column_config.NumberColumn(
                    format="percent"
                ),
            },
        )
    elif best.patterns:
        st.warning(
            "Los patrones actuales todavía no tienen muestra histórica en este "
            "régimen; no suman puntos."
        )
    else:
        st.caption("La última barra cerrada no contiene un patrón reconocido.")

    if report.errors:
        st.caption(
            f"{len(report.errors)} instrumentos no pudieron leerse; "
            "fueron excluidos y no generaron señales."
        )
    _operating_steps(state)


def _status_label(status: str) -> str:
    return {
        "SUPPORTED": "RESPALDADO",
        "INSUFFICIENT": "MUESTRA INSUFICIENTE",
        "WEAK": "DÉBIL",
    }.get(status, status)


def _action_label(action: str) -> str:
    return {
        "LOCKED": "BLOQUEADO · no evaluó entradas",
        "HOLD": "NO OPERAR · sin oportunidad viable",
        "SUBMITTED": "COMPRA DEMO ABIERTA",
        "POSITION_OPEN": "POSICIÓN ABIERTA · sin nueva entrada",
        "POSITION_MONITORED": "POSICIÓN REVISADA · sin cambios",
        "STOP_RAISED": "STOP ELEVADO",
        "LONG_CLOSED": "COMPRA CERRADA",
        "POSITION_CLOSED_REMOTE": "CIERRE MT5 CONFIRMADO",
        "DUPLICATE_BAR": "VELA YA PROCESADA",
        "BLOCKED": "OPERACIÓN BLOQUEADA",
        "CAPITAL_BLOCKED": "BUY BLOQUEADA POR CAPITAL",
        "DAILY_LIMIT": "LÍMITE DIARIO",
        "ASSISTANCE_REQUIRED": "AYUDA HUMANA REQUERIDA",
        "AUTHORIZATION_EXPIRED": "AUTORIZACIÓN DE 7 DÍAS CADUCADA",
        "CONNECTION_RETRY": "MT5 DESCONECTADO · REINTENTO SEGURO",
        "PREORDER_RETRY": "FALLO PREVIO A ORDEN · REINTENTO SEGURO",
        "CONNECTION_RECOVERED": "CONEXIÓN MT5 RECUPERADA",
        "STOP_REJECTED": "MT5 RECHAZÓ EL NUEVO STOP",
        "CLOSE_REJECTED": "MT5 RECHAZÓ EL CIERRE",
        "ERROR": "ERROR SEGURO · motor detenido",
    }.get(action, action)


def _capital_aware_decision(
    analysis: dict,
    capital_status: dict | None,
    minimum_score: float,
) -> str:
    if analysis["action"] == SignalAction.BUY.value:
        if capital_status and not capital_status["affordable"]:
            return "BLOQUEADA CAPITAL"
        return "CANDIDATA VIABLE"
    if (
        analysis["action"] == SignalAction.HOLD.value
        and float(analysis.get("bullish_score") or 0) >= minimum_score
    ):
        return "PRESEÑAL"
    return analysis["action"]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _format_utc_clock(value: str, timezone_name: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return _as_utc(parsed).astimezone(
        ZoneInfo(timezone_name)
    ).strftime("%H:%M")


def _operating_steps(state: dict) -> None:
    st.markdown(
        """
**Rutina sencilla:**

1. Mantenga Axi MT5 abierto en la cuenta demo.
2. Confirme que el worker esté en línea.
3. Analice los mercados.
4. Si aparece ESPERAR o SESGO BAJISTA, no haga nada.
5. Si aparece POSIBLE COMPRA, deje que los controles demo decidan el tamaño.
6. Con una compra abierta, el worker revisa precio, break-even, trailing y señal
   contraria cada minuto.
"""
    )
    if not state["armed"]:
        st.caption(
            "El análisis funciona bloqueado. Para operar automáticamente debe "
            "activar deliberadamente el modo demo."
        )
