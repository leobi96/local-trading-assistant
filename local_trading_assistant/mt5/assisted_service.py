from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import OrderStatus, SignalAction
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.mt5.execution_models import (
    Mt5AssistedProposal,
    Mt5OrderRequest,
)
from local_trading_assistant.mt5.risk import calculate_mt5_long_plan
from local_trading_assistant.storage.models import (
    ConnectedRiskStateRecord,
    Mt5ProposalRecord,
)

PREPARED = "PREPARED"
BLOCKED = "BLOCKED"
EXPIRED = "EXPIRED"
STALE = "STALE"
SUBMITTED = "SUBMITTED"
REJECTED = "REJECTED"
UNKNOWN = "UNKNOWN"


class Mt5DemoAssistedService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        broker,
        execution,
        settings: AppSettings,
    ) -> None:
        self.session_factory = session_factory
        self.broker = broker
        self.execution = execution
        self.settings = settings
        self._initialize_risk_state()

    def prepare(
        self, signal: TradingSignal, now: datetime | None = None
    ) -> Mt5AssistedProposal:
        self._require_enabled()
        now = now or datetime.now(timezone.utc)
        self._expire(now)
        existing = self._prepared(signal.symbol)
        if existing:
            return self._model(existing)
        context = self._context(signal)
        plan = context["plan"]
        proposal_id = f"mt5-{uuid.uuid4()}"
        details = {
            "environment": "mt5_demo",
            "signal": signal.model_dump(mode="json"),
            "raw_entry": context["entry"],
            "atr": context["atr"],
            "reason": plan.reason,
            "order_status": None,
        }
        record = Mt5ProposalRecord(
            id=proposal_id,
            status=PREPARED if plan.allowed else BLOCKED,
            symbol=signal.symbol,
            volume=plan.volume,
            entry_price=plan.entry_price or context["entry"],
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            risk_dollars=plan.risk_dollars,
            risk_percentage=plan.risk_percentage,
            notional=plan.notional,
            margin=plan.margin,
            expires_at=now
            + timedelta(minutes=self.settings.mt5.proposal_expiry_minutes),
            details=details,
        )
        with self.session_factory.begin() as session:
            session.add(record)
        return self.get(proposal_id)

    def confirm(
        self, proposal_id: str, phrase: str, now: datetime | None = None
    ) -> Mt5AssistedProposal:
        self._require_enabled()
        now = now or datetime.now(timezone.utc)
        record = self._record(proposal_id)
        if record is None:
            raise ConfigurationError("La propuesta MT5 no existe.")
        if phrase != self.confirmation_phrase(proposal_id):
            raise ConfigurationError("Frase de confirmación MT5 incorrecta.")
        if record.status != PREPARED:
            raise ConfigurationError(
                f"La propuesta MT5 no puede enviarse en estado {record.status}."
            )
        if now > _as_utc(record.expires_at):
            self._set(proposal_id, EXPIRED, "La propuesta MT5 caducó.")
            return self.get(proposal_id)
        signal = TradingSignal.model_validate(record.details["signal"])
        context = self._context(signal)
        deviation = abs(context["entry"] - record.details["raw_entry"]) / record.details[
            "raw_entry"
        ]
        plan = context["plan"]
        tolerance = max(context["constraints"]["amount_step"] / 2, 1e-12)
        if (
            deviation > self.settings.assisted.maximum_price_deviation_rate
            or not plan.allowed
            or abs(plan.volume - record.volume) > tolerance
        ):
            self._set(
                proposal_id,
                STALE,
                plan.reason
                if not plan.allowed
                else "Precio, cuenta o plan cambiaron; prepare otra propuesta.",
            )
            return self.get(proposal_id)
        with self.session_factory.begin() as session:
            stored = session.get(Mt5ProposalRecord, proposal_id)
            details = dict(stored.details)
            details["confirmed_entry"] = plan.entry_price
            details["confirmed_stop_loss"] = plan.stop_loss
            details["confirmed_take_profit"] = plan.take_profit
            stored.details = details
            stored.entry_price = plan.entry_price
            stored.stop_loss = plan.stop_loss
            stored.take_profit = plan.take_profit
            stored.risk_dollars = plan.risk_dollars
            stored.risk_percentage = plan.risk_percentage
            stored.notional = plan.notional
            stored.margin = plan.margin
        result = self.execution.submit(
            Mt5OrderRequest(
                client_order_id=f"mt5-assisted-{proposal_id}",
                symbol=record.symbol,
                volume=plan.volume,
                price=plan.entry_price,
                stop_loss=plan.stop_loss,
                take_profit=plan.take_profit,
            )
        )
        if result.status in {
            OrderStatus.OPEN.value,
            OrderStatus.PARTIALLY_FILLED.value,
            OrderStatus.FILLED.value,
        }:
            status = SUBMITTED
        elif result.status == OrderStatus.UNKNOWN.value:
            status = UNKNOWN
        else:
            status = REJECTED
        with self.session_factory.begin() as session:
            stored = session.get(Mt5ProposalRecord, proposal_id)
            details = dict(stored.details)
            details["order_status"] = result.status
            details["ticket"] = result.ticket
            details["reason"] = result.message or details["reason"]
            stored.details = details
            stored.status = status
        return self.get(proposal_id)

    def get(self, proposal_id: str) -> Mt5AssistedProposal:
        record = self._record(proposal_id)
        if record is None:
            raise ConfigurationError("La propuesta MT5 no existe.")
        return self._model(record)

    @staticmethod
    def confirmation_phrase(proposal_id: str) -> str:
        return f"CONFIRMAR MT5 DEMO {proposal_id}"

    def _context(self, signal: TradingSignal) -> dict:
        if signal.action != SignalAction.BUY:
            return self._blocked_context(signal, "NO OPERAR: la señal no es BUY.")
        minimum_score = (
            self.settings.mt5_automatic.minimum_signal_score
            if signal.source == "professional_multi_factor"
            else self.settings.strategy.minimum_buy_score
        )
        if signal.score < minimum_score:
            return self._blocked_context(
                signal, "NO OPERAR: la puntuación es insuficiente."
            )
        if self.broker.open_positions():
            return self._blocked_context(
                signal, "NO OPERAR: ya existe una posición MT5 global abierta."
            )
        ticker = self.broker.ticker(signal.symbol)
        constraints = self.broker.constraints(signal.symbol)
        entry = float(ticker["ask"])
        atr = float(signal.indicators.get("atr") or 0)
        bid = float(ticker["bid"])
        spread = (entry - bid) / ((entry + bid) / 2)
        account = self.broker.snapshot.account
        operating_equity = self._operating_equity(account.equity)
        operating_free_margin = min(
            account.free_margin, operating_equity
        )
        if not self._daily_risk_allows(
            account.equity, operating_equity
        ):
            return self._blocked_context(
                signal, "NO OPERAR: se alcanzó la pérdida diaria máxima."
            )
        preliminary_stop = entry - atr * self.settings.risk.stop_atr_multiple
        loss_one = self.broker.loss_for_one_lot(
            signal.symbol, entry, preliminary_stop
        )
        margin_one = self.broker.margin_for_one_lot(signal.symbol, entry)
        notional_one = self.broker.notional_for_one_lot(
            signal.symbol, entry
        )
        plan = calculate_mt5_long_plan(
            symbol=signal.symbol,
            equity=operating_equity,
            free_margin=operating_free_margin,
            entry_price=entry,
            atr=atr,
            spread_rate=spread,
            volume_min=constraints["minimum_amount"],
            volume_step=constraints["amount_step"],
            volume_max=constraints["maximum_amount"],
            contract_size=constraints["contract_size"],
            price_precision=constraints["price_precision"],
            minimum_stop_distance=(
                constraints["point"] * constraints["minimum_stop_points"]
            ),
            loss_for_one_lot=loss_one,
            margin_for_one_lot=margin_one,
            risk=self.settings.risk,
            settings=self.settings.mt5,
            notional_for_one_lot=notional_one,
        )
        return {
            "entry": entry,
            "atr": atr,
            "constraints": constraints,
            "plan": plan,
        }

    def _blocked_context(self, signal: TradingSignal, reason: str) -> dict:
        from local_trading_assistant.mt5.execution_models import Mt5TradePlan

        return {
            "entry": signal.observed_price,
            "atr": float(signal.indicators.get("atr") or 0),
            "constraints": {"amount_step": 0.01},
            "plan": Mt5TradePlan(
                allowed=False, reason=reason, symbol=signal.symbol
            ),
        }

    def _operating_equity(self, account_equity: float) -> float:
        configured = self.settings.mt5.demo_operating_capital
        if configured is None:
            return account_equity
        return min(account_equity, configured)

    def _daily_risk_allows(
        self, account_equity: float, operating_equity: float
    ) -> bool:
        with self.session_factory.begin() as session:
            state = session.get(ConnectedRiskStateRecord, "mt5_demo")
            if state.day_start_equity is None:
                state.day_start_equity = account_equity
            state.last_equity = account_equity
            state.realized_pnl_today = (
                account_equity - state.day_start_equity
            )
            return state.realized_pnl_today > -(
                operating_equity
                * self.settings.risk.maximum_daily_loss
            )

    def _initialize_risk_state(self) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        with self.session_factory.begin() as session:
            state = session.get(ConnectedRiskStateRecord, "mt5_demo")
            if state is None:
                session.add(
                    ConnectedRiskStateRecord(
                        environment="mt5_demo", pnl_date_utc=today
                    )
                )
            elif state.pnl_date_utc != today:
                state.pnl_date_utc = today
                state.day_start_equity = None
                state.last_equity = None
                state.realized_pnl_today = 0

    def _expire(self, now: datetime) -> None:
        with self.session_factory.begin() as session:
            records = session.scalars(
                select(Mt5ProposalRecord).where(
                    Mt5ProposalRecord.status == PREPARED
                )
            ).all()
            for record in records:
                if now > _as_utc(record.expires_at):
                    record.status = EXPIRED

    def _prepared(self, symbol: str):
        with self.session_factory() as session:
            return session.scalar(
                select(Mt5ProposalRecord).where(
                    Mt5ProposalRecord.symbol == symbol,
                    Mt5ProposalRecord.status == PREPARED,
                )
            )

    def _record(self, proposal_id: str):
        with self.session_factory() as session:
            return session.get(Mt5ProposalRecord, proposal_id)

    def _set(self, proposal_id: str, status: str, reason: str) -> None:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ProposalRecord, proposal_id)
            record.status = status
            details = dict(record.details)
            details["reason"] = reason
            record.details = details

    def _model(self, record: Mt5ProposalRecord) -> Mt5AssistedProposal:
        return Mt5AssistedProposal(
            id=record.id,
            status=record.status,
            symbol=record.symbol,
            volume=record.volume,
            entry_price=record.entry_price,
            stop_loss=record.stop_loss,
            take_profit=record.take_profit,
            risk_dollars=record.risk_dollars,
            risk_percentage=record.risk_percentage,
            notional=record.notional,
            margin=record.margin,
            reason=str(record.details.get("reason") or ""),
            expires_at=_as_utc(record.expires_at),
            confirmation_phrase=self.confirmation_phrase(record.id),
            order_status=record.details.get("order_status"),
        )

    def _require_enabled(self) -> None:
        if not self.settings.mt5.enabled:
            raise ConfigurationError("MT5 está desactivado.")
        if not self.settings.mt5.demo_execution_enabled:
            raise ConfigurationError("La ejecución MT5 demo está desactivada.")
        if self.settings.mt5.allow_real_trading:
            raise ConfigurationError("La cuenta real MT5 está prohibida.")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
