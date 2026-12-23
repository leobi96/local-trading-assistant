from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.assisted.models import AssistedProposal
from local_trading_assistant.config.settings import AppSettings
from local_trading_assistant.core.enums import OrderStatus
from local_trading_assistant.core.exceptions import ConfigurationError
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.execution.execution_engine import (
    ACTIVE_STATUSES,
    SandboxExecutionEngine,
)
from local_trading_assistant.execution.models import SandboxOrderRequest
from local_trading_assistant.risk.models import (
    MarketConstraints,
    RiskState,
    TradeRequest,
)
from local_trading_assistant.risk.risk_engine import RiskEngine
from local_trading_assistant.storage.models import (
    AssistedProposalRecord,
    ConnectedRiskStateRecord,
)

PREPARED = "PREPARED"
BLOCKED = "BLOCKED"
STALE = "STALE"
EXPIRED = "EXPIRED"
CANCELLED = "CANCELLED"
SUBMITTED = "SUBMITTED"
REJECTED = "REJECTED"
UNKNOWN = "UNKNOWN"


class AssistedTradingService:
    """Prepara y confirma propuestas; no existe ruta de envío sin confirmación."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        exchange,
        execution_engine: SandboxExecutionEngine,
        settings: AppSettings,
    ) -> None:
        self.session_factory = session_factory
        self.exchange = exchange
        self.execution = execution_engine
        self.settings = settings
        self.risk_engine = RiskEngine(settings.risk, settings.paper)
        self._initialize_risk_state()

    def prepare(
        self, signal: TradingSignal, now: datetime | None = None
    ) -> AssistedProposal:
        self._require_enabled()
        now = now or datetime.now(timezone.utc)
        self._expire_old(now)
        existing = self._prepared_for_symbol(signal.symbol)
        if existing is not None:
            return self._to_model(existing)

        ticker, constraints, balance, spread = self._market_context(signal.symbol)
        raw_entry = ticker.get("ask") or ticker.get("last")
        atr = signal.indicators.get("atr")
        if not raw_entry or not atr:
            raise ConfigurationError(
                "No hay precio ask o ATR válido para preparar la propuesta."
            )
        state = self._risk_state(
            signal.symbol, balance, float(raw_entry), constraints
        )
        duplicate = any(
            item["status"] in ACTIVE_STATUSES for item in self.execution.list_orders()
        )
        plan = self.risk_engine.evaluate(
            TradeRequest(
                signal=signal,
                entry_price=float(raw_entry),
                atr=float(atr),
                estimated_spread_rate=spread,
                maximum_spread_rate=self.settings.risk.maximum_spread_rate,
                data_is_complete=True,
                market_is_available=True,
                duplicate_order=duplicate,
            ),
            state,
            constraints,
            now,
        )
        proposal_id = f"proposal-{uuid.uuid4()}"
        expires_at = now + timedelta(
            minutes=self.settings.assisted.proposal_expiry_minutes
        )
        status = PREPARED if plan.allowed else BLOCKED
        details = {
            "environment": "sandbox",
            "signal": signal.model_dump(mode="json"),
            "raw_entry_price": float(raw_entry),
            "atr": float(atr),
            "estimated_fee": plan.estimated_fee,
            "estimated_slippage": plan.estimated_slippage,
            "remaining_cash": plan.remaining_cash,
            "reason": plan.reason,
            "constraints": constraints.model_dump(),
            "order_status": None,
        }
        record = AssistedProposalRecord(
            id=proposal_id,
            status=status,
            symbol=signal.symbol,
            side="BUY",
            quantity=plan.quantity,
            entry_price=plan.entry_price or float(raw_entry),
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            risk_dollars=plan.risk_dollars,
            risk_percentage=plan.risk_percentage,
            expires_at=expires_at,
            details=details,
        )
        with self.session_factory.begin() as session:
            session.add(record)
        return self.get(proposal_id)

    def confirm(
        self,
        proposal_id: str,
        confirmation: str,
        now: datetime | None = None,
    ) -> AssistedProposal:
        self._require_enabled()
        now = now or datetime.now(timezone.utc)
        record = self._record(proposal_id)
        if record is None:
            raise ConfigurationError("La propuesta no existe.")
        expected = self.confirmation_phrase(proposal_id)
        if confirmation != expected:
            raise ConfigurationError("Frase de confirmación incorrecta.")
        if record.status != PREPARED:
            raise ConfigurationError(
                f"La propuesta no puede enviarse en estado {record.status}."
            )
        if now > _as_utc(record.expires_at):
            self._set_status(proposal_id, EXPIRED, "La propuesta caducó.")
            return self.get(proposal_id)
        if self.execution.state()["halted"]:
            self._set_status(
                proposal_id, BLOCKED, "La ejecución sandbox está detenida."
            )
            return self.get(proposal_id)

        ticker, constraints, balance, spread = self._market_context(record.symbol)
        current_price = ticker.get("ask") or ticker.get("last")
        original_raw = float(record.details["raw_entry_price"])
        deviation = abs(float(current_price) - original_raw) / original_raw
        if deviation > self.settings.assisted.maximum_price_deviation_rate:
            self._set_status(
                proposal_id,
                STALE,
                "El precio cambió demasiado; prepare una nueva propuesta.",
            )
            return self.get(proposal_id)

        signal = TradingSignal.model_validate(record.details["signal"])
        state = self._risk_state(
            record.symbol, balance, original_raw, constraints
        )
        duplicate = any(
            item["status"] in ACTIVE_STATUSES for item in self.execution.list_orders()
        )
        revalidated = self.risk_engine.evaluate(
            TradeRequest(
                signal=signal,
                entry_price=original_raw,
                atr=float(record.details["atr"]),
                estimated_spread_rate=spread,
                maximum_spread_rate=self.settings.risk.maximum_spread_rate,
                data_is_complete=True,
                market_is_available=True,
                duplicate_order=duplicate,
            ),
            state,
            constraints,
            now,
        )
        precision_tolerance = 10 ** (-constraints.amount_precision)
        if (
            not revalidated.allowed
            or abs(revalidated.quantity - record.quantity) > precision_tolerance
            or revalidated.stop_loss != record.stop_loss
            or revalidated.take_profit != record.take_profit
        ):
            self._set_status(
                proposal_id,
                STALE,
                revalidated.reason
                if not revalidated.allowed
                else "El saldo o plan de riesgo cambió; prepare otra propuesta.",
            )
            return self.get(proposal_id)

        result = self.execution.submit_order(
            SandboxOrderRequest(
                symbol=record.symbol,
                side="BUY",
                amount=record.quantity,
                price=record.entry_price,
                client_order_id=f"assisted-{proposal_id}",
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
            stored = session.get(AssistedProposalRecord, proposal_id)
            details = dict(stored.details)
            details["order_status"] = result.status
            details["client_order_id"] = result.client_order_id
            details["exchange_order_id"] = result.exchange_order_id
            details["reason"] = result.message or details["reason"]
            stored.details = details
            stored.status = status
        return self.get(proposal_id)

    def cancel(self, proposal_id: str) -> bool:
        record = self._record(proposal_id)
        if record is None or record.status != PREPARED:
            return False
        self._set_status(proposal_id, CANCELLED, "Cancelada manualmente.")
        return True

    def get(self, proposal_id: str) -> AssistedProposal:
        record = self._record(proposal_id)
        if record is None:
            raise ConfigurationError("La propuesta no existe.")
        return self._to_model(record)

    def list_proposals(self, limit: int = 50) -> list[AssistedProposal]:
        with self.session_factory() as session:
            records = session.scalars(
                select(AssistedProposalRecord)
                .order_by(AssistedProposalRecord.created_at.desc())
                .limit(limit)
            ).all()
        return [self._to_model(item) for item in records]

    @staticmethod
    def confirmation_phrase(proposal_id: str) -> str:
        return f"CONFIRMAR PROPUESTA {proposal_id}"

    def _market_context(self, symbol: str):
        ticker = self.exchange.fetch_ticker(symbol)
        if not (ticker.get("ask") or ticker.get("last")):
            raise ConfigurationError("Sandbox no devolvió un precio utilizable.")
        raw_constraints = self.exchange.fetch_market_constraints(symbol)
        constraints = MarketConstraints(
            minimum_amount=raw_constraints.get("minimum_amount")
            or self.settings.paper.default_minimum_amount,
            minimum_cost=raw_constraints.get("minimum_cost")
            or self.settings.paper.default_minimum_cost,
            amount_precision=(
                raw_constraints.get("amount_precision")
                if raw_constraints.get("amount_precision") is not None
                else self.settings.paper.default_amount_precision
            ),
            price_precision=(
                raw_constraints.get("price_precision")
                if raw_constraints.get("price_precision") is not None
                else self.settings.paper.default_price_precision
            ),
        )
        balance = self.execution.fetch_balance()
        bid, ask = ticker.get("bid"), ticker.get("ask")
        spread = (
            (ask - bid) / ((ask + bid) / 2)
            if bid and ask and ask >= bid
            else 0
        )
        return ticker, constraints, balance, spread

    def _risk_state(
        self,
        symbol: str,
        balance: dict,
        price: float,
        constraints: MarketConstraints,
    ) -> RiskState:
        base, quote = symbol.split("/", maxsplit=1)
        free = balance.get("free") or {}
        total = balance.get("total") or {}
        quote_free = float(free.get(quote) or 0)
        base_total = float(total.get(base) or 0)
        quote_total = float(total.get(quote) or quote_free)
        total_capital = quote_total + base_total * price
        capped_capital = min(
            total_capital,
            self.settings.sandbox.maximum_test_order_quote
            / self.settings.risk.maximum_capital_fraction,
        )
        open_positions = (
            1 if base_total * price >= constraints.minimum_cost else 0
        )
        with self.session_factory.begin() as session:
            connected = session.get(ConnectedRiskStateRecord, "sandbox")
            if connected.day_start_equity is None:
                connected.day_start_equity = total_capital
            connected.last_equity = total_capital
            connected.realized_pnl_today = (
                total_capital - connected.day_start_equity
            )
            state = self.execution.state()
            return RiskState(
                capital=max(capped_capital, 0.00000001),
                available_cash=min(
                    quote_free, self.settings.sandbox.maximum_test_order_quote
                ),
                realized_pnl_today=connected.realized_pnl_today,
                open_positions=open_positions,
                consecutive_losses=connected.consecutive_losses,
                locked_after_losses=connected.locked_after_losses,
                last_loss_at=connected.last_loss_at,
                emergency_stop=state["halted"],
            )

    def _initialize_risk_state(self) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        with self.session_factory.begin() as session:
            state = session.get(ConnectedRiskStateRecord, "sandbox")
            if state is None:
                session.add(
                    ConnectedRiskStateRecord(
                        environment="sandbox", pnl_date_utc=today
                    )
                )
            elif state.pnl_date_utc != today:
                state.realized_pnl_today = 0
                state.pnl_date_utc = today
                state.day_start_equity = None
                state.last_equity = None

    def _expire_old(self, now: datetime) -> None:
        with self.session_factory.begin() as session:
            records = session.scalars(
                select(AssistedProposalRecord).where(
                    AssistedProposalRecord.status == PREPARED
                )
            ).all()
            for record in records:
                if now > _as_utc(record.expires_at):
                    record.status = EXPIRED
                    details = dict(record.details)
                    details["reason"] = "La propuesta caducó."
                    record.details = details

    def _prepared_for_symbol(self, symbol: str):
        with self.session_factory() as session:
            return session.scalar(
                select(AssistedProposalRecord).where(
                    AssistedProposalRecord.symbol == symbol,
                    AssistedProposalRecord.status == PREPARED,
                )
            )

    def _record(self, proposal_id: str):
        with self.session_factory() as session:
            return session.get(AssistedProposalRecord, proposal_id)

    def _set_status(self, proposal_id: str, status: str, reason: str) -> None:
        with self.session_factory.begin() as session:
            record = session.get(AssistedProposalRecord, proposal_id)
            record.status = status
            details = dict(record.details)
            details["reason"] = reason
            record.details = details

    def _to_model(self, record: AssistedProposalRecord) -> AssistedProposal:
        return AssistedProposal(
            id=record.id,
            status=record.status,
            symbol=record.symbol,
            side=record.side,
            quantity=record.quantity,
            entry_price=record.entry_price,
            stop_loss=record.stop_loss,
            take_profit=record.take_profit,
            risk_dollars=record.risk_dollars,
            risk_percentage=record.risk_percentage,
            estimated_fee=float(record.details.get("estimated_fee") or 0),
            estimated_slippage=float(
                record.details.get("estimated_slippage") or 0
            ),
            remaining_cash=float(record.details.get("remaining_cash") or 0),
            reason=str(record.details.get("reason") or ""),
            expires_at=_as_utc(record.expires_at),
            confirmation_phrase=self.confirmation_phrase(record.id),
            order_status=record.details.get("order_status"),
        )

    def _require_enabled(self) -> None:
        if not self.settings.assisted.enabled:
            raise ConfigurationError(
                "El modo asistido está desactivado en la configuración."
            )
        if not self.settings.sandbox.enabled:
            raise ConfigurationError("Sandbox debe estar habilitado.")
        if self.settings.assisted.environment != "sandbox":
            raise ConfigurationError(
                "Fase 5 solo permite modo asistido contra sandbox."
            )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
