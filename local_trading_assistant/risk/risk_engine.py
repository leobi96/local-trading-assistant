from __future__ import annotations

from datetime import datetime, timedelta, timezone

from local_trading_assistant.config.settings import PaperSettings, RiskSettings
from local_trading_assistant.core.enums import SignalAction
from local_trading_assistant.risk.models import (
    MarketConstraints,
    RiskState,
    TradePlan,
    TradeRequest,
)
from local_trading_assistant.risk.position_sizing import calculate_position_size


class RiskEngine:
    def __init__(self, settings: RiskSettings, paper: PaperSettings) -> None:
        self.settings = settings
        self.paper = paper

    def evaluate(
        self,
        request: TradeRequest,
        state: RiskState,
        constraints: MarketConstraints,
        now: datetime | None = None,
    ) -> TradePlan:
        now = now or datetime.now(timezone.utc)
        blocked = self._blocking_reason(request, state, now)
        if blocked:
            return TradePlan(
                allowed=False,
                reason=blocked,
                symbol=request.signal.symbol,
                entry_price=request.entry_price,
                remaining_cash=state.available_cash,
            )
        expected_entry = request.entry_price * (1 + self.paper.slippage_rate)
        if self.settings.stop_method == "atr":
            stop_loss = expected_entry - (
                request.atr * self.settings.stop_atr_multiple
            )
        else:
            stop_loss = expected_entry * (
                1 - self.settings.fixed_stop_percentage
            )
        risk_distance = expected_entry - stop_loss
        take_profit = expected_entry + (
            risk_distance * self.settings.reward_risk_ratio
        )
        return calculate_position_size(
            symbol=request.signal.symbol,
            capital=state.capital,
            available_cash=state.available_cash,
            entry_price=request.entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            risk_fraction=self.settings.risk_per_trade,
            maximum_capital_fraction=self.settings.maximum_capital_fraction,
            commission_rate=self.paper.commission_rate,
            slippage_rate=self.paper.slippage_rate,
            constraints=constraints,
            entry_reason="; ".join(request.signal.reasons_for),
        )

    def _blocking_reason(
        self, request: TradeRequest, state: RiskState, now: datetime
    ) -> str | None:
        if state.emergency_stop:
            return "NO OPERAR: la parada de emergencia está activa."
        if state.locked_after_losses or (
            state.consecutive_losses >= self.settings.maximum_consecutive_losses
        ):
            return (
                "NO OPERAR: tres pérdidas consecutivas; se requiere "
                "reactivación manual."
            )
        if state.realized_pnl_today <= -(
            state.capital * self.settings.maximum_daily_loss
        ):
            return "NO OPERAR: se alcanzó la pérdida diaria máxima."
        if request.duplicate_order:
            return "NO OPERAR: se detectó una orden duplicada."
        if state.open_positions >= self.settings.maximum_open_positions:
            return "NO OPERAR: ya existe una posición abierta."
        if state.last_loss_at is not None:
            last_loss = state.last_loss_at
            if last_loss.tzinfo is None:
                last_loss = last_loss.replace(tzinfo=timezone.utc)
            if now < last_loss + timedelta(minutes=self.settings.cooldown_minutes):
                return "NO OPERAR: periodo de espera después de una pérdida."
        if request.signal.action is not SignalAction.BUY:
            return "NO OPERAR: la señal no es de compra."
        if not request.data_is_complete:
            return "NO OPERAR: los datos no están completos o actualizados."
        if not request.market_is_available:
            return "NO OPERAR: el mercado o exchange no está disponible."
        if request.estimated_spread_rate > request.maximum_spread_rate:
            return "NO OPERAR: el spread es demasiado alto."
        return None
