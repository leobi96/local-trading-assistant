from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.automatic.models import (
    ReadinessCriterion,
    ReadinessReport,
)
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import OrderStatus
from local_trading_assistant.storage.models import (
    BalanceRecord,
    ExecutionStateRecord,
    OrderRecord,
    PaperAccountStateRecord,
)


class ReadinessEvaluator:
    def __init__(
        self, session_factory: sessionmaker[Session], settings: AppSettings
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings

    def evaluate(self, now: datetime | None = None) -> ReadinessReport:
        now = now or datetime.now(timezone.utc)
        with self.session_factory() as session:
            balances = session.scalars(
                select(BalanceRecord)
                .where(BalanceRecord.mode == "paper")
                .order_by(BalanceRecord.created_at)
            ).all()
            orders = session.scalars(select(OrderRecord)).all()
            execution = session.get(ExecutionStateRecord, "sandbox")
            paper_state = session.get(PaperAccountStateRecord, 1)

        first_date = _as_utc(balances[0].created_at) if balances else now
        paper_days = max(0, (now - first_date).days)
        paper_closed = [
            item
            for item in orders
            if item.payload.get("environment") != "sandbox"
            and item.payload.get("side") == "SELL"
            and item.payload.get("net_pnl") is not None
        ]
        pnl = [float(item.payload["net_pnl"]) for item in paper_closed]
        net_result = sum(pnl)
        expectancy = net_result / len(pnl) if pnl else 0.0
        drawdown = _maximum_drawdown([item.total for item in balances])

        sandbox_orders = [
            item for item in orders if item.payload.get("environment") == "sandbox"
        ]
        sandbox_statuses = {item.status for item in sandbox_orders}
        unknown = any(item.status == OrderStatus.UNKNOWN.value for item in sandbox_orders)
        critical_pending = bool(
            unknown
            or (execution and execution.halted)
            or (
                paper_state
                and (paper_state.emergency_stop or paper_state.locked_after_losses)
            )
        )
        sandbox_complete = bool(
            OrderStatus.FILLED.value in sandbox_statuses
            and OrderStatus.CANCELLED.value in sandbox_statuses
            and not unknown
            and not (execution and execution.halted)
        )
        criteria = [
            _criterion("paper_days", "Días de paper trading", paper_days >= 30, paper_days, "≥ 30"),
            _criterion(
                "paper_trades",
                "Operaciones paper cerradas",
                len(paper_closed) >= 100,
                len(paper_closed),
                "≥ 100",
            ),
            _criterion(
                "net_result",
                "Resultado después de costes",
                net_result > 0,
                f"${net_result:,.2f}",
                "> $0",
            ),
            _criterion(
                "expectancy",
                "Expectativa por operación",
                expectancy > 0,
                f"${expectancy:,.4f}",
                "> $0",
            ),
            _criterion(
                "drawdown",
                "Drawdown paper máximo",
                drawdown <= self.settings.automatic.maximum_allowed_drawdown,
                f"{drawdown:.2%}",
                f"≤ {self.settings.automatic.maximum_allowed_drawdown:.2%}",
            ),
            _criterion(
                "critical_errors",
                "Errores críticos pendientes",
                not critical_pending,
                "Ninguno" if not critical_pending else "Pendientes",
                "Ninguno",
            ),
            _criterion(
                "tests",
                "Pruebas automáticas aprobadas",
                self.settings.automatic.tests_approved,
                str(self.settings.automatic.tests_approved),
                "True",
            ),
            _criterion(
                "sandbox",
                "Prueba sandbox completa",
                sandbox_complete,
                str(sandbox_complete),
                "True",
            ),
        ]
        return ReadinessReport(
            ready=all(item.passed for item in criteria), criteria=criteria
        )


def _criterion(key, label, passed, value, required) -> ReadinessCriterion:
    return ReadinessCriterion(
        key=key,
        label=label,
        passed=bool(passed),
        value=str(value),
        required=str(required),
    )


def _maximum_drawdown(values: list[float]) -> float:
    peak = 0.0
    maximum = 0.0
    for value in values:
        peak = max(peak, float(value))
        if peak > 0:
            maximum = max(maximum, (peak - float(value)) / peak)
    return maximum


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
