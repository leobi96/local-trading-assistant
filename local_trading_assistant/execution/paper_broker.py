from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.config.settings import PaperSettings, RiskSettings
from local_trading_assistant.core.enums import (
    OrderStatus,
    PositionStatus,
    SignalAction,
)
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.risk.models import (
    MarketConstraints,
    RiskState,
    TradePlan,
    TradeRequest,
)
from local_trading_assistant.risk.risk_engine import RiskEngine
from local_trading_assistant.storage.models import (
    BalanceRecord,
    OrderRecord,
    PaperAccountStateRecord,
    PaperPositionStateRecord,
    PositionRecord,
    RiskEventRecord,
    TradeRecord,
)

RESET_CONFIRMATION = "REINICIAR CUENTA PAPER"
REACTIVATE_CONFIRMATION = "REACTIVAR PAPER TRADING"


class PaperBroker:
    """Broker local persistente; toda entrada pasa por RiskEngine."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        paper_settings: PaperSettings,
        risk_settings: RiskSettings,
        random_source: Callable[[], float] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.paper = paper_settings
        self.risk_settings = risk_settings
        self.risk_engine = RiskEngine(risk_settings, paper_settings)
        self.random_source = random_source or random.random
        self.initialize_account()

    def initialize_account(self) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        with self.session_factory.begin() as session:
            account = session.get(PaperAccountStateRecord, 1)
            if account is None:
                account = PaperAccountStateRecord(
                    id=1,
                    starting_capital=self.paper.initial_capital,
                    available_cash=self.paper.initial_capital,
                    realized_pnl_today=0,
                    pnl_date_utc=today,
                )
                session.add(account)
                session.add(
                    BalanceRecord(
                        mode="paper",
                        currency=self.paper.quote_currency,
                        total=self.paper.initial_capital,
                        available=self.paper.initial_capital,
                    )
                )
            elif account.pnl_date_utc != today:
                account.realized_pnl_today = 0
                account.pnl_date_utc = today

    def account_snapshot(self, mark_price: float | None = None) -> dict:
        self.initialize_account()
        with self.session_factory() as session:
            account = session.get(PaperAccountStateRecord, 1)
            position = session.scalar(
                select(PositionRecord).where(
                    PositionRecord.status == PositionStatus.OPEN.value
                )
            )
            position_value = (
                position.quantity * mark_price
                if position is not None and mark_price is not None
                else 0
            )
            return {
                "starting_capital": account.starting_capital,
                "available_cash": account.available_cash,
                "total_capital": account.available_cash + position_value,
                "realized_pnl_today": account.realized_pnl_today,
                "consecutive_losses": account.consecutive_losses,
                "locked_after_losses": account.locked_after_losses,
                "last_loss_at": account.last_loss_at,
                "emergency_stop": account.emergency_stop,
                "position": self._position_dict(session, position),
            }

    def submit_signal(
        self,
        signal: TradingSignal,
        *,
        atr: float,
        constraints: MarketConstraints,
        bid: float | None = None,
        ask: float | None = None,
        spread_rate: float = 0,
        data_is_complete: bool = True,
        market_is_available: bool = True,
        client_order_id: str | None = None,
        now: datetime | None = None,
    ) -> TradePlan:
        self.initialize_account()
        now = now or datetime.now(timezone.utc)
        client_order_id = client_order_id or f"paper-{uuid.uuid4()}"
        entry_price = ask or signal.observed_price
        with self.session_factory.begin() as session:
            account = session.get(PaperAccountStateRecord, 1)
            duplicate = session.scalar(
                select(OrderRecord.id).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )
            open_count = len(
                session.scalars(
                    select(PositionRecord).where(
                        PositionRecord.status == PositionStatus.OPEN.value
                    )
                ).all()
            )
            state = RiskState(
                capital=max(account.available_cash, 0.00000001),
                available_cash=account.available_cash,
                realized_pnl_today=account.realized_pnl_today,
                open_positions=open_count,
                consecutive_losses=account.consecutive_losses,
                locked_after_losses=account.locked_after_losses,
                last_loss_at=account.last_loss_at,
                emergency_stop=account.emergency_stop,
            )
            request = TradeRequest(
                signal=signal,
                entry_price=entry_price,
                atr=atr,
                estimated_spread_rate=spread_rate,
                maximum_spread_rate=self.risk_settings.maximum_spread_rate,
                data_is_complete=data_is_complete,
                market_is_available=market_is_available,
                duplicate_order=duplicate is not None,
            )
            plan = self.risk_engine.evaluate(request, state, constraints, now)
            if not plan.allowed:
                if duplicate is None:
                    self._record_order(
                        session,
                        client_order_id,
                        OrderStatus.REJECTED,
                        {"risk_decision": plan.model_dump(mode="json")},
                    )
                self._record_risk_event(session, plan.reason)
                return plan
            if self.random_source() < self.paper.rejection_probability:
                rejected = plan.model_copy(
                    update={
                        "allowed": False,
                        "reason": "ORDEN SIMULADA RECHAZADA.",
                    }
                )
                self._record_order(
                    session,
                    client_order_id,
                    OrderStatus.REJECTED,
                    {"risk_decision": rejected.model_dump(mode="json")},
                )
                return rejected

            execution_price = plan.entry_price
            notional = plan.quantity * execution_price
            fee = notional * self.paper.commission_rate
            total_cost = notional + fee
            if total_cost > account.available_cash + 1e-9:
                blocked = plan.model_copy(
                    update={
                        "allowed": False,
                        "reason": (
                            "NO OPERAR: el capital disponible no permite una "
                            "operación segura."
                        ),
                    }
                )
                self._record_order(
                    session,
                    client_order_id,
                    OrderStatus.REJECTED,
                    {"risk_decision": blocked.model_dump(mode="json")},
                )
                return blocked
            account.available_cash -= total_cost
            position = PositionRecord(
                symbol=signal.symbol,
                status=PositionStatus.OPEN.value,
                quantity=plan.quantity,
                entry_price=execution_price,
                stop_loss=plan.stop_loss,
                take_profit=plan.take_profit,
            )
            session.add(position)
            session.flush()
            session.add(
                PaperPositionStateRecord(
                    position_id=position.id,
                    initial_stop=plan.stop_loss,
                    highest_price=execution_price,
                    entry_fee=fee,
                    entry_reason=plan.entry_reason,
                    opened_at=now,
                )
            )
            session.add(
                TradeRecord(
                    symbol=signal.symbol,
                    side=SignalAction.BUY.value,
                    quantity=plan.quantity,
                    price=execution_price,
                    fee=fee,
                )
            )
            self._record_order(
                session,
                client_order_id,
                OrderStatus.EXECUTED,
                {
                    "side": "BUY",
                    "position_id": position.id,
                    "price": execution_price,
                    "quantity": plan.quantity,
                    "fee": fee,
                    "reason": plan.entry_reason,
                    "stop_loss": plan.stop_loss,
                    "take_profit": plan.take_profit,
                },
            )
            self._record_balance(session, account, execution_price, position)
            return plan

    def preview_signal(
        self,
        signal: TradingSignal,
        *,
        atr: float,
        constraints: MarketConstraints,
        ask: float | None = None,
        spread_rate: float = 0,
        data_is_complete: bool = True,
        market_is_available: bool = True,
        now: datetime | None = None,
    ) -> TradePlan:
        self.initialize_account()
        now = now or datetime.now(timezone.utc)
        with self.session_factory() as session:
            account = session.get(PaperAccountStateRecord, 1)
            open_count = len(
                session.scalars(
                    select(PositionRecord).where(
                        PositionRecord.status == PositionStatus.OPEN.value
                    )
                ).all()
            )
            state = RiskState(
                capital=max(account.available_cash, 0.00000001),
                available_cash=account.available_cash,
                realized_pnl_today=account.realized_pnl_today,
                open_positions=open_count,
                consecutive_losses=account.consecutive_losses,
                locked_after_losses=account.locked_after_losses,
                last_loss_at=account.last_loss_at,
                emergency_stop=account.emergency_stop,
            )
        return self.risk_engine.evaluate(
            TradeRequest(
                signal=signal,
                entry_price=ask or signal.observed_price,
                atr=atr,
                estimated_spread_rate=spread_rate,
                maximum_spread_rate=self.risk_settings.maximum_spread_rate,
                data_is_complete=data_is_complete,
                market_is_available=market_is_available,
            ),
            state,
            constraints,
            now,
        )

    def update_position(
        self,
        *,
        observed_price: float,
        bid: float | None = None,
        opposite_signal: bool = False,
        emergency: bool = False,
        now: datetime | None = None,
    ) -> dict | None:
        self.initialize_account()
        now = now or datetime.now(timezone.utc)
        with self.session_factory.begin() as session:
            account = session.get(PaperAccountStateRecord, 1)
            position = session.scalar(
                select(PositionRecord).where(
                    PositionRecord.status == PositionStatus.OPEN.value
                )
            )
            if position is None:
                return None
            detail = session.scalar(
                select(PaperPositionStateRecord).where(
                    PaperPositionStateRecord.position_id == position.id
                )
            )
            detail.highest_price = max(detail.highest_price, observed_price)
            initial_risk = position.entry_price - detail.initial_stop
            activation = position.entry_price + (
                initial_risk * self.risk_settings.trailing_activation_r
            )
            if detail.highest_price >= activation:
                trailing_stop = detail.highest_price - initial_risk
                position.stop_loss = max(position.stop_loss, trailing_stop)

            reason = None
            if emergency or account.emergency_stop:
                reason = "Parada de emergencia"
            elif observed_price <= position.stop_loss:
                reason = "Stop loss"
            elif observed_price >= position.take_profit:
                reason = "Take profit"
            elif opposite_signal:
                reason = "Señal contraria"
            if reason is None:
                return self._position_dict(session, position)
            return self._close_position(
                session,
                account,
                position,
                detail,
                bid or observed_price,
                reason,
                now,
            )

    def set_emergency_stop(self, active: bool) -> None:
        with self.session_factory.begin() as session:
            account = session.get(PaperAccountStateRecord, 1)
            account.emergency_stop = active
            self._record_risk_event(
                session,
                "Parada de emergencia activada"
                if active
                else "Parada de emergencia desactivada manualmente",
            )

    def reactivate_after_losses(self, confirmation: str) -> bool:
        if confirmation != REACTIVATE_CONFIRMATION:
            return False
        with self.session_factory.begin() as session:
            account = session.get(PaperAccountStateRecord, 1)
            account.locked_after_losses = False
            account.consecutive_losses = 0
        return True

    def reset_account(self, confirmation: str, capital: float | None = None) -> bool:
        if confirmation != RESET_CONFIRMATION:
            return False
        capital = capital or self.paper.initial_capital
        if capital < 10:
            raise ValueError("El capital paper mínimo es 10")
        with self.session_factory.begin() as session:
            for position in session.scalars(
                select(PositionRecord).where(
                    PositionRecord.status == PositionStatus.OPEN.value
                )
            ):
                position.status = PositionStatus.CLOSED.value
            for order in session.scalars(
                select(OrderRecord).where(OrderRecord.status == OrderStatus.OPEN.value)
            ):
                order.status = OrderStatus.CANCELLED.value
            account = session.get(PaperAccountStateRecord, 1)
            account.starting_capital = capital
            account.available_cash = capital
            account.realized_pnl_today = 0
            account.pnl_date_utc = datetime.now(timezone.utc).date().isoformat()
            account.consecutive_losses = 0
            account.locked_after_losses = False
            account.last_loss_at = None
            account.emergency_stop = False
            session.add(
                BalanceRecord(
                    mode="paper",
                    currency=self.paper.quote_currency,
                    total=capital,
                    available=capital,
                )
            )
        return True

    def create_pending_order(self, payload: dict) -> str:
        client_order_id = f"paper-{uuid.uuid4()}"
        with self.session_factory.begin() as session:
            self._record_order(
                session, client_order_id, OrderStatus.OPEN, payload
            )
        return client_order_id

    def cancel_order(self, client_order_id: str) -> bool:
        with self.session_factory.begin() as session:
            order = session.scalar(
                select(OrderRecord).where(
                    OrderRecord.client_order_id == client_order_id
                )
            )
            if order is None or order.status != OrderStatus.OPEN.value:
                return False
            order.status = OrderStatus.CANCELLED.value
            return True

    def order_history(self, limit: int = 100) -> list[dict]:
        with self.session_factory() as session:
            orders = session.scalars(
                select(OrderRecord).order_by(OrderRecord.created_at.desc()).limit(limit)
            ).all()
        return [
            {
                "client_order_id": item.client_order_id,
                "status": item.status,
                "created_at": item.created_at,
                **item.payload,
            }
            for item in orders
        ]

    def _close_position(
        self, session, account, position, detail, market_price, reason, now
    ) -> dict:
        execution_price = market_price * (1 - self.paper.slippage_rate)
        notional = position.quantity * execution_price
        exit_fee = notional * self.paper.commission_rate
        account.available_cash += notional - exit_fee
        gross_pnl = position.quantity * (execution_price - position.entry_price)
        net_pnl = gross_pnl - detail.entry_fee - exit_fee
        account.realized_pnl_today += net_pnl
        if net_pnl < 0:
            account.consecutive_losses += 1
            account.last_loss_at = now
            if (
                account.consecutive_losses
                >= self.risk_settings.maximum_consecutive_losses
            ):
                account.locked_after_losses = True
                self._record_risk_event(
                    session,
                    "Tres pérdidas consecutivas: paper trading bloqueado.",
                )
        else:
            account.consecutive_losses = 0
        position.status = PositionStatus.CLOSED.value
        session.add(
            TradeRecord(
                symbol=position.symbol,
                side=SignalAction.SELL.value,
                quantity=position.quantity,
                price=execution_price,
                fee=exit_fee,
            )
        )
        self._record_order(
            session,
            f"paper-{uuid.uuid4()}",
            OrderStatus.EXECUTED,
            {
                "side": "SELL",
                "position_id": position.id,
                "price": execution_price,
                "quantity": position.quantity,
                "fee": exit_fee,
                "gross_pnl": gross_pnl,
                "net_pnl": net_pnl,
                "reason": reason,
            },
        )
        self._record_balance(session, account, execution_price, None)
        return {
            "closed": True,
            "reason": reason,
            "net_pnl": net_pnl,
            "execution_price": execution_price,
        }

    def _record_order(self, session, client_order_id, status, payload) -> None:
        session.add(
            OrderRecord(
                client_order_id=client_order_id,
                status=status.value,
                payload=payload,
            )
        )

    def _record_balance(self, session, account, mark_price, position) -> None:
        position_value = position.quantity * mark_price if position is not None else 0
        session.add(
            BalanceRecord(
                mode="paper",
                currency=self.paper.quote_currency,
                total=account.available_cash + position_value,
                available=account.available_cash,
            )
        )

    def _record_risk_event(self, session, message: str) -> None:
        session.add(
            RiskEventRecord(
                event_type="PAPER_RISK",
                severity="WARNING",
                message=message,
            )
        )

    def _position_dict(self, session, position) -> dict | None:
        if position is None:
            return None
        detail = session.scalar(
            select(PaperPositionStateRecord).where(
                PaperPositionStateRecord.position_id == position.id
            )
        )
        return {
            "id": position.id,
            "symbol": position.symbol,
            "quantity": position.quantity,
            "entry_price": position.entry_price,
            "stop_loss": position.stop_loss,
            "initial_stop": detail.initial_stop,
            "take_profit": position.take_profit,
            "highest_price": detail.highest_price,
            "entry_fee": detail.entry_fee,
            "entry_reason": detail.entry_reason,
            "opened_at": detail.opened_at,
        }
