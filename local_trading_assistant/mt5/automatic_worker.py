from __future__ import annotations

import logging
import msvcrt
import time
from datetime import datetime, timezone
from pathlib import Path

from local_trading_assistant.analysis.scanner import Mt5ProfessionalScanner
from local_trading_assistant.analysis.bearish_shadow import (
    Mt5BearishShadowEvaluationService,
)
from local_trading_assistant.analysis.opportunity_funnel import (
    Mt5OpportunityFunnelService,
)
from local_trading_assistant.analysis.opportunity_evidence import (
    Mt5OpportunityEvidenceService,
)
from local_trading_assistant.analysis.opportunity_validation import (
    Mt5OpportunityValidationService,
)
from local_trading_assistant.analysis.shadow_evaluation import (
    Mt5ShadowEvaluationService,
)
from local_trading_assistant.analysis.staged_setup import (
    Mt5StagedLongSetupService,
)
from local_trading_assistant.analysis.staged_window_comparison import (
    Mt5StagedWindowComparisonService,
)
from local_trading_assistant.config.settings import PROJECT_ROOT, get_settings
from local_trading_assistant.core.exceptions import Mt5ConnectionError
from local_trading_assistant.logging_config import configure_logging
from local_trading_assistant.mt5.assisted_service import Mt5DemoAssistedService
from local_trading_assistant.mt5.automatic_controller import (
    Mt5AutomaticController,
)
from local_trading_assistant.mt5.capital_eligibility import (
    evaluate_capital_eligibility,
)
from local_trading_assistant.mt5.demo_broker import Mt5DemoBroker
from local_trading_assistant.mt5.execution_engine import Mt5DemoExecutionEngine
from local_trading_assistant.mt5.execution_universe import (
    Mt5ExecutionUniverseService,
)
from local_trading_assistant.mt5.position_manager import (
    Mt5DemoPositionManager,
)
from local_trading_assistant.notifications.service import WindowsToastBackend
from local_trading_assistant.notifications.telegram import (
    TelegramNotificationService,
)
from local_trading_assistant.security import redact_secrets
from local_trading_assistant.storage.database import (
    create_database_engine,
    create_session_factory,
    initialize_database,
)
from local_trading_assistant.storage.repositories import (
    Mt5CycleEventRepository,
)

logger = logging.getLogger(__name__)


class SingleWorkerLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        if self.handle.tell() == 0:
            self.handle.write(b"0")
            self.handle.flush()
        self.handle.seek(0)
        try:
            msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            self.handle.close()
            raise RuntimeError(
                "Ya existe un worker automático MT5 ejecutándose."
            ) from exc
        return self

    def __exit__(self, exc_type, exc, traceback):
        if self.handle is not None:
            self.handle.seek(0)
            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.handle.close()


def run_armed_cycle(
    settings,
    session_factory,
    notifier=None,
    mobile_notifier=None,
    runtime_state: dict | None = None,
) -> dict:
    started_at = datetime.now(timezone.utc)
    repository = Mt5CycleEventRepository(session_factory)
    runtime_state = runtime_state if runtime_state is not None else {}
    try:
        result = _execute_cycle(
            settings, session_factory, notifier=notifier
        )
    except Exception as exc:
        event_id = repository.record(
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            result={
                "action": "ERROR",
                "reason": redact_secrets(exc),
            },
        )
        _publish_mobile(
            settings,
            session_factory,
            event_id,
            {"action": "ERROR", "reason": redact_secrets(exc)},
            mobile_notifier=mobile_notifier,
        )
        raise
    if result.get("action") == "PREORDER_RETRY":
        consecutive = int(
            runtime_state.get("consecutive_preorder_errors", 0)
        ) + 1
        runtime_state["consecutive_preorder_errors"] = consecutive
        result["consecutive_preorder_errors"] = consecutive
        result["maximum_consecutive_preorder_errors"] = (
            settings.mt5_automatic.maximum_consecutive_preorder_errors
        )
        if consecutive >= (
            settings.mt5_automatic.maximum_consecutive_preorder_errors
        ):
            original_reason = result["reason"]
            result = Mt5AutomaticController(
                session_factory, settings
            ).require_assistance(
                (
                    f"El análisis falló {consecutive} veces consecutivas antes "
                    f"de preparar una orden. Último error: {original_reason}"
                ),
                notifier=notifier,
            )
            result["preorder_retry_limit_reached"] = True
    else:
        runtime_state.pop("consecutive_preorder_errors", None)
    if result.get("action") == "CONNECTION_RETRY":
        outage_id = runtime_state.get("connection_outage_id")
        if outage_id is None:
            outage_id = started_at.isoformat()
            runtime_state["connection_outage_id"] = outage_id
            runtime_state["connection_outage_started_at"] = started_at
        result["outage_id"] = outage_id
    elif runtime_state.get("connection_outage_id"):
        recovery = {
            "action": "CONNECTION_RECOVERED",
            "reason": (
                "MT5 volvió a responder antes de enviar una orden. "
                "El worker demo continúa con los controles de riesgo activos."
            ),
            "outage_id": runtime_state["connection_outage_id"],
        }
        recovery_event_id = repository.record(
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            result=recovery,
        )
        _publish_mobile(
            settings,
            session_factory,
            recovery_event_id,
            recovery,
            mobile_notifier=mobile_notifier,
        )
        runtime_state.pop("connection_outage_id", None)
        runtime_state.pop("connection_outage_started_at", None)
    event_id = repository.record(
        started_at=started_at,
        completed_at=datetime.now(timezone.utc),
        result=result,
    )
    _publish_mobile(
        settings,
        session_factory,
        event_id,
        result,
        mobile_notifier=mobile_notifier,
    )
    return result


def _publish_mobile(
    settings,
    session_factory,
    event_id: int,
    result: dict,
    *,
    mobile_notifier=None,
) -> None:
    try:
        service = mobile_notifier or TelegramNotificationService(
            session_factory, settings.notifications
        )
        service.publish_cycle(event_id, result)
        publish_funnel = getattr(service, "publish_funnel", None)
        funnel = result.get("opportunity_funnel") or {}
        if callable(publish_funnel) and funnel:
            publish_funnel(
                event_id,
                funnel,
                timezone_name=settings.timezone,
                report_hour=(
                    settings.mt5_opportunity_funnel.daily_report_hour_local
                ),
            )
    except Exception as exc:
        logger.warning(
            "No se pudo procesar el aviso móvil; el ciclo MT5 no se repite: %s",
            redact_secrets(exc),
        )


def _execute_cycle(settings, session_factory, notifier=None) -> dict:
    notifier = notifier or WindowsToastBackend()
    controller = Mt5AutomaticController(session_factory, settings)
    position_manager = Mt5DemoPositionManager(session_factory, settings)
    state = controller.status()
    if state["assistance_required"] or state["emergency_stop"]:
        return {"action": "LOCKED", "reason": state["reason"]}
    if not state["armed"] and position_manager.active_state() is None:
        if "caducó" in str(state.get("reason") or ""):
            unlocked_at = state.get("unlocked_at")
            return {
                "action": "AUTHORIZATION_EXPIRED",
                "reason": state["reason"],
                "authorization_id": (
                    unlocked_at.isoformat()
                    if unlocked_at is not None
                    else "desconocida"
                ),
            }
        return {"action": "LOCKED"}
    try:
        report = Mt5ProfessionalScanner(settings, session_factory).scan()
    except Mt5ConnectionError as exc:
        return _connection_retry(
            exc, "lectura inicial de mercado"
        )
    except Exception as exc:
        return {
            "action": "PREORDER_RETRY",
            "reason": (
                "El análisis falló antes de preparar o enviar una orden: "
                f"{redact_secrets(exc)}. Se permite un reintento seguro y "
                "acotado."
            ),
            "order_was_sent": False,
        }
    if not report.analyses and report.errors:
        result = {
            "action": "CONNECTION_RETRY",
            "reason": (
                "MT5 no entregó datos utilizables para ningún instrumento; "
                "se reintentará sin desarmar la cuenta demo."
            ),
            "evaluated_instruments": 0,
            "read_errors": len(report.errors),
        }
        funnel = _evaluate_opportunity_funnel(
            settings,
            session_factory,
            report,
            capital_eligibility={},
            cycle_result=result,
            staged_setup={},
        )
        return _with_report(
            result,
            report,
            opportunity_funnel=funnel,
        )
    broker = Mt5DemoBroker(settings.mt5)
    try:
        try:
            broker.connect()
        except Mt5ConnectionError as exc:
            return _connection_retry(
                exc, "validación previa de la cuenta demo"
            )
        staged_setup = _apply_staged_setup(
            settings,
            session_factory,
            report,
            allow_trigger=not bool(broker.open_positions()),
        )
        execution = Mt5DemoExecutionEngine(
            session_factory, broker, settings.mt5
        )
        assisted = Mt5DemoAssistedService(
            session_factory, broker, execution, settings
        )
        capital_eligibility = evaluate_capital_eligibility(
            report, broker, settings
        )
        shadow_evaluation = _evaluate_shadow_candidates(
            settings,
            session_factory,
            report,
            capital_eligibility,
        )
        bearish_shadow = _evaluate_bearish_shadow(
            settings,
            session_factory,
            report,
        )
        staged_window_comparison = _compare_staged_windows(
            settings,
            session_factory,
            report,
        )
        execution_universe = Mt5ExecutionUniverseService(
            session_factory, settings
        ).build(report, capital_eligibility)
        management = position_manager.manage(
            report,
            broker=broker,
            execution=execution,
            notifier=notifier,
        )
        if management["action"] != "NO_POSITION":
            return _finalize_cycle_result(
                management,
                report,
                settings=settings,
                session_factory=session_factory,
                capital_eligibility=capital_eligibility,
                shadow_evaluation=shadow_evaluation,
                staged_setup=staged_setup,
                bearish_shadow=bearish_shadow,
                staged_window_comparison=staged_window_comparison,
                execution_universe=execution_universe,
            )
        if not state["armed"]:
            return _finalize_cycle_result(
                {"action": "LOCKED"},
                report,
                settings=settings,
                session_factory=session_factory,
                capital_eligibility=capital_eligibility,
                shadow_evaluation=shadow_evaluation,
                staged_setup=staged_setup,
                bearish_shadow=bearish_shadow,
                staged_window_comparison=staged_window_comparison,
                execution_universe=execution_universe,
            )
        result = controller.process_report(
            report,
            broker=broker,
            execution=execution,
            assisted=assisted,
            notifier=notifier,
            capital_eligibility=capital_eligibility,
            candidate_priority=execution_universe["priority_by_symbol"],
        )
        return _finalize_cycle_result(
            result,
            report,
            settings=settings,
            session_factory=session_factory,
            capital_eligibility=capital_eligibility,
            shadow_evaluation=shadow_evaluation,
            staged_setup=staged_setup,
            bearish_shadow=bearish_shadow,
            staged_window_comparison=staged_window_comparison,
            execution_universe=execution_universe,
        )
    finally:
        broker.close()


def _finalize_cycle_result(
    result: dict,
    report,
    *,
    settings,
    session_factory,
    capital_eligibility,
    shadow_evaluation,
    staged_setup,
    bearish_shadow,
    staged_window_comparison,
    execution_universe,
) -> dict:
    opportunity_funnel = _evaluate_opportunity_funnel(
        settings,
        session_factory,
        report,
        capital_eligibility=capital_eligibility,
        cycle_result=result,
        staged_setup=staged_setup,
    )
    return _with_report(
        result,
        report,
        capital_eligibility=capital_eligibility,
        shadow_evaluation=shadow_evaluation,
        staged_setup=staged_setup,
        bearish_shadow=bearish_shadow,
        staged_window_comparison=staged_window_comparison,
        execution_universe=execution_universe,
        opportunity_funnel=opportunity_funnel,
    )


def _evaluate_opportunity_funnel(
    settings,
    session_factory,
    report,
    *,
    capital_eligibility,
    cycle_result,
    staged_setup,
) -> dict:
    try:
        return Mt5OpportunityFunnelService(
            session_factory, settings
        ).process(
            report,
            capital_eligibility=capital_eligibility,
            cycle_result=cycle_result,
            staged_setup=staged_setup,
        )
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "El embudo de oportunidades falló sin alterar la ejecución: %s",
            message,
        )
        return {
            "enabled": True,
            "status": "ERROR",
            "error": message,
        }


def _connection_retry(exc: Exception, stage: str) -> dict:
    return {
        "action": "CONNECTION_RETRY",
        "reason": (
            f"Conexión MT5 temporalmente no disponible durante {stage}: "
            f"{redact_secrets(exc)}. No se envió ninguna orden y el worker "
            "volverá a intentarlo automáticamente."
        ),
    }


def _evaluate_shadow_candidates(
    settings,
    session_factory,
    report,
    capital_eligibility,
) -> dict:
    try:
        result = Mt5ShadowEvaluationService(
            session_factory, settings
        ).process(
            report,
            capital_eligibility=capital_eligibility,
        )
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "La evaluación en sombra falló sin alterar la ejecución demo: %s",
            message,
        )
        result = {
            "enabled": True,
            "status": "ERROR",
            "error": message,
        }
    try:
        result["opportunity_evidence"] = Mt5OpportunityEvidenceService(
            session_factory, settings
        ).build()
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "El informe segmentado de evidencia falló sin alterar la "
            "ejecución demo: %s",
            message,
        )
        result["opportunity_evidence"] = {
            "enabled": True,
            "observational_only": True,
            "status": "ERROR",
            "error": message,
        }
    try:
        result["opportunity_validation"] = (
            Mt5OpportunityValidationService(
                session_factory, settings
            ).refresh()
        )
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "La validación fuera de muestra falló sin alterar la ejecución "
            "demo: %s",
            message,
        )
        result["opportunity_validation"] = {
            "enabled": True,
            "observational_only": True,
            "execution_filters_changed": False,
            "automatic_apply_filters": False,
            "status": "ERROR",
            "error": message,
        }
    return result


def _evaluate_bearish_shadow(
    settings,
    session_factory,
    report,
) -> dict:
    try:
        return Mt5BearishShadowEvaluationService(
            session_factory, settings
        ).process(report)
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "El laboratorio bajista falló sin habilitar ventas en corto: %s",
            message,
        )
        return {
            "enabled": True,
            "observational_only": True,
            "short_orders_enabled": False,
            "status": "ERROR",
            "error": message,
        }


def _compare_staged_windows(
    settings,
    session_factory,
    report,
) -> dict:
    try:
        return Mt5StagedWindowComparisonService(
            session_factory, settings
        ).process(report)
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "La comparación de ventanas M15 falló sin cambiar la ejecución: %s",
            message,
        )
        return {
            "enabled": True,
            "observational_only": True,
            "execution_window_unchanged": True,
            "status": "ERROR",
            "error": message,
        }


def _apply_staged_setup(
    settings,
    session_factory,
    report,
    *,
    allow_trigger: bool,
) -> dict:
    try:
        return Mt5StagedLongSetupService(
            session_factory, settings
        ).process(
            report,
            allow_trigger=allow_trigger,
        )
    except Exception as exc:
        message = redact_secrets(exc)
        logger.warning(
            "El setup secuencial falló y no habilitó ninguna compra: %s",
            message,
        )
        return {
            "enabled": True,
            "status": "ERROR",
            "error": message,
        }


def _with_report(
    result: dict,
    report,
    *,
    capital_eligibility=None,
    shadow_evaluation=None,
    staged_setup=None,
    bearish_shadow=None,
    staged_window_comparison=None,
    execution_universe=None,
    opportunity_funnel=None,
) -> dict:
    enriched = dict(result)
    enriched["evaluated_instruments"] = len(report.analyses)
    enriched["read_errors"] = len(report.errors)
    if report.errors:
        enriched["read_error_details"] = {
            symbol: redact_secrets(message)
            for symbol, message in report.errors.items()
        }
    if report.time_integrity:
        enriched["time_integrity"] = dict(report.time_integrity)
    if report.market_universe:
        enriched["market_universe"] = dict(report.market_universe)
    if shadow_evaluation:
        enriched["shadow_evaluation"] = dict(shadow_evaluation)
    if staged_setup:
        enriched["staged_setup"] = dict(staged_setup)
    if bearish_shadow:
        enriched["bearish_shadow"] = dict(bearish_shadow)
    if staged_window_comparison:
        enriched["staged_window_comparison"] = dict(
            staged_window_comparison
        )
    if execution_universe:
        enriched["execution_universe"] = dict(execution_universe)
    if opportunity_funnel:
        enriched["opportunity_funnel"] = dict(opportunity_funnel)
    if capital_eligibility:
        statuses = [
            item.model_dump()
            for item in capital_eligibility.values()
        ]
        enriched["capital_eligibility"] = statuses
        enriched["affordable_instruments"] = sum(
            item["affordable"] for item in statuses
        )
        affordable_symbols = {
            item["symbol"] for item in statuses if item["affordable"]
        }
        best_affordable = next(
            (
                item
                for item in report.analyses
                if item.symbol in affordable_symbols
            ),
            None,
        )
        if best_affordable is not None:
            enriched["best_affordable_analysis"] = _analysis_summary(
                best_affordable
            )
    if report.analyses:
        enriched["best_analysis"] = _analysis_summary(report.analyses[0])
    return enriched


def _analysis_summary(best) -> dict:
    return {
        "symbol": best.symbol,
        "category": best.category,
        "timeframe": best.timeframe,
        "timestamp": best.timestamp.isoformat(),
        "price": best.price,
        "action": best.action.value,
        "bullish_score": best.bullish_score,
        "bearish_score": best.bearish_score,
        "quality_score": best.quality_score,
        "confidence": best.confidence,
        "regime": best.regime.value,
        "patterns": [
            {
                "name": item.name,
                "direction": item.direction,
                "strength": item.strength,
            }
            for item in best.patterns
        ],
        "reasons": best.reasons[:5],
        "warnings": best.warnings[:5],
        "multi_timeframe": (
            getattr(best, "multi_timeframe").model_dump(mode="json")
            if getattr(best, "multi_timeframe", None) is not None
            else None
        ),
    }


def _persist_safety_latch(controller, reason: str, notifier) -> bool:
    """Persists an emergency; failure keeps the caller locally latched."""
    try:
        controller.require_assistance(reason)
    except Exception as exc:
        logger.critical(
            "No se pudo persistir la parada de seguridad; el worker permanece "
            "bloqueado en memoria y volverá a intentarlo: %s",
            redact_secrets(exc),
        )
        return False
    try:
        notifier.send(
            "MT5 Demo · AYUDA HUMANA REQUERIDA",
            (
                f"{reason} El worker quedó bloqueado y no enviará órdenes "
                "hasta una recuperación manual."
            ),
            controller.settings.notifications.review_url,
        )
    except Exception as exc:
        logger.warning(
            "La parada quedó persistida, pero falló su aviso de pantalla: %s",
            redact_secrets(exc),
        )
    return True


def main() -> None:
    configure_logging()
    settings = get_settings()
    engine = create_database_engine(
        settings.database.url, settings.database.echo
    )
    initialize_database(engine)
    session_factory = create_session_factory(engine)
    controller = Mt5AutomaticController(session_factory, settings)
    notifier = WindowsToastBackend()
    lock_path = PROJECT_ROOT / "data" / "mt5_automatic_worker.lock"
    with SingleWorkerLock(lock_path):
        logger.info(
            "Worker MT5 demo iniciado. Permanece bloqueado hasta activación manual."
        )
        runtime_state: dict = {}
        latched_assistance_reason: str | None = None
        while True:
            cycle_started = time.monotonic()
            try:
                if latched_assistance_reason is not None:
                    if not _persist_safety_latch(
                        controller,
                        latched_assistance_reason,
                        notifier,
                    ):
                        time.sleep(5)
                        continue
                    latched_assistance_reason = None
                controller.heartbeat()
                result = run_armed_cycle(
                    settings,
                    session_factory,
                    notifier=notifier,
                    runtime_state=runtime_state,
                )
                if result["action"] != "LOCKED":
                    logger.info("Ciclo MT5 demo: %s", result["action"])
            except KeyboardInterrupt:
                controller.lock("Worker detenido manualmente.")
                logger.info("Worker MT5 demo detenido.")
                break
            except Exception as exc:
                safe_error = redact_secrets(exc)
                reason = f"Error del worker: {safe_error}"
                logger.error(
                    "Ciclo automático MT5 falló; se activa bloqueo local: %s",
                    safe_error,
                )
                if not _persist_safety_latch(
                    controller, reason, notifier
                ):
                    latched_assistance_reason = reason
            elapsed = time.monotonic() - cycle_started
            time.sleep(
                max(
                    1,
                    settings.mt5_automatic.scan_interval_seconds - elapsed,
                )
            )


if __name__ == "__main__":
    main()
