from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from local_trading_assistant.backtesting.models import BacktestResult
from local_trading_assistant.core.models import TradingSignal
from local_trading_assistant.core.json_safe import to_json_compatible
from local_trading_assistant.storage.models import (
    BacktestResultRecord,
    CandleRecord,
    MobileNotificationRecord,
    Mt5BearishShadowOpportunityRecord,
    Mt5CycleEventRecord,
    Mt5ManagedPositionRecord,
    Mt5OpportunityFunnelRecord,
    Mt5OpportunityValidationSnapshotRecord,
    Mt5ShadowOpportunityRecord,
    Mt5StagedLongSetupRecord,
    Mt5StagedWindowComparisonRecord,
    PatternPerformanceRecord,
    SignalRecord,
)


class CandleRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def upsert_frame(self, exchange: str, frame: pd.DataFrame) -> int:
        rows = [
            {
                "exchange": exchange,
                "symbol": row.symbol,
                "timeframe": row.timeframe,
                "timestamp": row.timestamp.to_pydatetime(),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "downloaded_at": row.downloaded_at,
            }
            for row in frame.itertuples(index=False)
        ]
        if not rows:
            return 0
        with self.session_factory.begin() as session:
            statement = insert(CandleRecord).values(rows)
            statement = statement.on_conflict_do_update(
                index_elements=["exchange", "symbol", "timeframe", "timestamp"],
                set_={
                    "open": statement.excluded.open,
                    "high": statement.excluded.high,
                    "low": statement.excluded.low,
                    "close": statement.excluded.close,
                    "volume": statement.excluded.volume,
                    "downloaded_at": statement.excluded.downloaded_at,
                },
            )
            session.execute(statement)
        return len(rows)

    def latest(
        self, exchange: str, symbol: str, timeframe: str, limit: int
    ) -> pd.DataFrame:
        with self.session_factory() as session:
            records = session.scalars(
                select(CandleRecord)
                .where(
                    CandleRecord.exchange == exchange,
                    CandleRecord.symbol == symbol,
                    CandleRecord.timeframe == timeframe,
                )
                .order_by(CandleRecord.timestamp.desc())
                .limit(limit)
            ).all()
        records.reverse()
        return pd.DataFrame(
            [
                {
                    "timestamp": r.timestamp,
                    "open": r.open,
                    "high": r.high,
                    "low": r.low,
                    "close": r.close,
                    "volume": r.volume,
                    "symbol": r.symbol,
                    "timeframe": r.timeframe,
                }
                for r in records
            ]
        )


class SignalRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def save(self, signal: TradingSignal) -> None:
        with self.session_factory.begin() as session:
            session.add(
                SignalRecord(
                    symbol=signal.symbol,
                    timeframe=signal.timeframe,
                    action=signal.action.value,
                    score=signal.score,
                    observed_price=signal.observed_price,
                    signal_timestamp=signal.timestamp,
                    details=signal.model_dump(mode="json"),
                )
            )


class BacktestResultRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def save(self, result: BacktestResult) -> int:
        record = BacktestResultRecord(
            name=f"{result.config.symbol} {result.config.timeframe} {result.segment}",
            parameters={
                **result.config.model_dump(mode="json"),
                "segment": result.segment,
                "started_at": result.started_at.isoformat(),
                "ended_at": result.ended_at.isoformat(),
            },
            metrics=result.metrics,
        )
        with self.session_factory.begin() as session:
            session.add(record)
            session.flush()
            return record.id

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(BacktestResultRecord)
                .order_by(BacktestResultRecord.created_at.desc())
                .limit(limit)
            ).all()
        return [
            {
                "id": record.id,
                "name": record.name,
                "created_at": record.created_at,
                **record.metrics,
            }
            for record in records
        ]


class PatternPerformanceRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def upsert_analysis(self, analysis) -> int:
        rows = [
            {
                "symbol": analysis.symbol,
                "timeframe": analysis.timeframe,
                **item.model_dump(),
            }
            for item in analysis.pattern_performance
        ]
        if not rows:
            return 0
        with self.session_factory.begin() as session:
            statement = insert(PatternPerformanceRecord).values(rows)
            statement = statement.on_conflict_do_update(
                index_elements=[
                    "symbol",
                    "timeframe",
                    "pattern_code",
                    "direction",
                    "regime",
                    "horizon_bars",
                ],
                set_={
                    "pattern_name": statement.excluded.pattern_name,
                    "samples": statement.excluded.samples,
                    "wins": statement.excluded.wins,
                    "win_rate": statement.excluded.win_rate,
                    "average_net_return": (
                        statement.excluded.average_net_return
                    ),
                    "average_win": statement.excluded.average_win,
                    "average_loss": statement.excluded.average_loss,
                    "status": statement.excluded.status,
                    "evaluated_at": pd.Timestamp.utcnow().to_pydatetime(),
                },
            )
            session.execute(statement)
        return len(rows)

    def recent(self, limit: int = 100) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(PatternPerformanceRecord)
                .order_by(PatternPerformanceRecord.evaluated_at.desc())
                .limit(limit)
            ).all()
        return [
            {
                "symbol": item.symbol,
                "timeframe": item.timeframe,
                "pattern_code": item.pattern_code,
                "pattern_name": item.pattern_name,
                "direction": item.direction,
                "regime": item.regime,
                "horizon_bars": item.horizon_bars,
                "samples": item.samples,
                "wins": item.wins,
                "win_rate": item.win_rate,
                "average_net_return": item.average_net_return,
                "average_win": item.average_win,
                "average_loss": item.average_loss,
                "status": item.status,
                "evaluated_at": item.evaluated_at,
            }
            for item in records
        ]


class Mt5CycleEventRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def record(
        self,
        *,
        started_at,
        completed_at,
        result: dict,
    ) -> int:
        safe_result = to_json_compatible(result)
        action = str(safe_result.get("action") or "UNKNOWN")
        reason = str(
            safe_result.get("reason") or _cycle_action_text(action)
        )
        with self.session_factory.begin() as session:
            record = Mt5CycleEventRecord(
                started_at=started_at,
                completed_at=completed_at,
                action=action,
                symbol=safe_result.get("symbol"),
                reason=reason,
                details=safe_result,
            )
            session.add(record)
            session.flush()
            return record.id

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5CycleEventRecord)
                .order_by(Mt5CycleEventRecord.completed_at.desc())
                .limit(limit)
            ).all()
        return [
            {
                "id": item.id,
                "started_at": item.started_at,
                "completed_at": item.completed_at,
                "action": item.action,
                "symbol": item.symbol,
                "reason": item.reason,
                "details": item.details,
            }
            for item in records
        ]

    def latest(self) -> dict | None:
        rows = self.recent(1)
        return rows[0] if rows else None

    def health_summary(self, hours: int = 24) -> dict:
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5CycleEventRecord).where(
                    Mt5CycleEventRecord.completed_at >= since
                )
            ).all()
        stopped_actions = {
            "LOCKED",
            "ERROR",
            "ASSISTANCE_REQUIRED",
            "AUTHORIZATION_EXPIRED",
        }
        stopped = sum(item.action in stopped_actions for item in records)
        errors = sum(
            item.action in {
                "ERROR",
                "ASSISTANCE_REQUIRED",
                "PREORDER_RETRY",
            }
            or "Error del worker" in str(item.reason or "")
            for item in records
        )
        return {
            "hours": hours,
            "cycles": len(records),
            "active_cycles": len(records) - stopped,
            "stopped_cycles": stopped,
            "error_cycles": errors,
            "active_rate": (
                (len(records) - stopped) / len(records)
                if records
                else None
            ),
        }

    def closed_trades(self, limit: int = 100) -> list[dict]:
        with self.session_factory() as session:
            events = session.scalars(
                select(Mt5CycleEventRecord)
                .where(
                    Mt5CycleEventRecord.action.in_(
                        ["LONG_CLOSED", "POSITION_CLOSED_REMOTE"]
                    )
                )
                .order_by(Mt5CycleEventRecord.completed_at.desc())
                .limit(limit)
            ).all()
            positions = {
                item.ticket: item
                for item in session.scalars(
                    select(Mt5ManagedPositionRecord)
                ).all()
            }
        seen: set[str] = set()
        rows: list[dict] = []
        for event in events:
            ticket = str((event.details or {}).get("ticket") or "")
            if not ticket or ticket in seen:
                continue
            seen.add(ticket)
            position = positions.get(ticket)
            rows.append(
                {
                    "ticket": ticket,
                    "symbol": event.symbol,
                    "closed_at": event.completed_at,
                    "entry_price": (
                        position.entry_price if position is not None else None
                    ),
                    "exit_price": (event.details or {}).get("exit_price"),
                    "volume": (
                        position.volume if position is not None else None
                    ),
                    "realized_profit": (event.details or {}).get(
                        "realized_profit"
                    ),
                    "reason": event.reason,
                }
            )
        return rows

    def realized_pnl_summary(self) -> dict:
        rows = self.closed_trades()
        values = [
            float(item["realized_profit"])
            for item in rows
            if item["realized_profit"] is not None
        ]
        return {
            "closed_trades": len(values),
            "wins": sum(value > 0 for value in values),
            "losses": sum(value < 0 for value in values),
            "realized_profit": round(sum(values), 2),
        }


class Mt5ShadowOpportunityRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def add_if_missing(self, values: dict) -> bool:
        key = values["shadow_key"]
        with self.session_factory.begin() as session:
            if session.get(Mt5ShadowOpportunityRecord, key) is not None:
                return False
            session.add(Mt5ShadowOpportunityRecord(**values))
        return True

    def pending(self, limit: int = 500) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5ShadowOpportunityRecord)
                .where(Mt5ShadowOpportunityRecord.status == "PENDING")
                .order_by(Mt5ShadowOpportunityRecord.signal_timestamp.asc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    def resolve(
        self,
        shadow_key: str,
        *,
        exit_timestamp: datetime,
        exit_price: float,
        gross_return: float,
        net_return: float,
        maximum_favorable_excursion: float,
        maximum_adverse_excursion: float,
        resolved_at: datetime,
    ) -> bool:
        with self.session_factory.begin() as session:
            record = session.get(Mt5ShadowOpportunityRecord, shadow_key)
            if record is None or record.status != "PENDING":
                return False
            record.status = "RESOLVED"
            record.exit_timestamp = exit_timestamp
            record.exit_price = exit_price
            record.gross_return = gross_return
            record.net_return = net_return
            record.maximum_favorable_excursion = maximum_favorable_excursion
            record.maximum_adverse_excursion = maximum_adverse_excursion
            record.favorable = net_return > 0
            record.resolved_at = resolved_at
        return True

    def summary(self, *, minimum_samples: int = 30) -> dict:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5ShadowOpportunityRecord).order_by(
                    Mt5ShadowOpportunityRecord.signal_timestamp.desc()
                )
            ).all()
        pending = sum(item.status == "PENDING" for item in records)
        resolved = [item for item in records if item.status == "RESOLVED"]
        favorable = sum(bool(item.favorable) for item in resolved)
        net_returns = [
            float(item.net_return)
            for item in resolved
            if item.net_return is not None
        ]
        return {
            "pending": pending,
            "resolved": len(resolved),
            "favorable": favorable,
            "favorable_rate": (
                favorable / len(resolved) if resolved else None
            ),
            "average_net_return": (
                sum(net_returns) / len(net_returns) if net_returns else None
            ),
            "minimum_sample_reached": len(resolved) >= minimum_samples,
            "minimum_resolved_samples": minimum_samples,
        }

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5ShadowOpportunityRecord)
                .order_by(Mt5ShadowOpportunityRecord.signal_timestamp.desc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    def resolved(
        self,
        *,
        since: datetime | None = None,
        limit: int = 10000,
    ) -> list[dict]:
        statement = select(Mt5ShadowOpportunityRecord).where(
            Mt5ShadowOpportunityRecord.status == "RESOLVED"
        )
        if since is not None:
            statement = statement.where(
                Mt5ShadowOpportunityRecord.signal_timestamp >= since
            )
        statement = statement.order_by(
            Mt5ShadowOpportunityRecord.signal_timestamp.desc()
        ).limit(limit)
        with self.session_factory() as session:
            records = session.scalars(statement).all()
        return [self._as_dict(item) for item in records]

    def performance_by_symbol(self) -> dict[str, dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5ShadowOpportunityRecord).where(
                    Mt5ShadowOpportunityRecord.status == "RESOLVED"
                )
            ).all()
        grouped: dict[str, list[float]] = {}
        for item in records:
            if item.net_return is None:
                continue
            grouped.setdefault(item.symbol, []).append(
                float(item.net_return)
            )
        return {
            symbol: _performance_summary(values)
            for symbol, values in grouped.items()
        }

    @staticmethod
    def _as_dict(item: Mt5ShadowOpportunityRecord) -> dict:
        return {
            "shadow_key": item.shadow_key,
            "symbol": item.symbol,
            "timeframe": item.timeframe,
            "signal_timestamp": item.signal_timestamp,
            "entry_price": item.entry_price,
            "bullish_score": item.bullish_score,
            "bearish_score": item.bearish_score,
            "quality_score": item.quality_score,
            "regime": item.regime,
            "blockers": list(item.blockers or []),
            "horizon_bars": item.horizon_bars,
            "estimated_cost_rate": item.estimated_cost_rate,
            "status": item.status,
            "exit_timestamp": item.exit_timestamp,
            "exit_price": item.exit_price,
            "gross_return": item.gross_return,
            "net_return": item.net_return,
            "maximum_favorable_excursion": (
                item.maximum_favorable_excursion
            ),
            "maximum_adverse_excursion": item.maximum_adverse_excursion,
            "favorable": item.favorable,
            "created_at": item.created_at,
            "resolved_at": item.resolved_at,
        }


class Mt5BearishShadowOpportunityRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def add_if_missing(self, values: dict) -> bool:
        key = values["shadow_key"]
        with self.session_factory.begin() as session:
            if session.get(Mt5BearishShadowOpportunityRecord, key) is not None:
                return False
            session.add(Mt5BearishShadowOpportunityRecord(**values))
        return True

    def pending(self, limit: int = 500) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5BearishShadowOpportunityRecord)
                .where(Mt5BearishShadowOpportunityRecord.status == "PENDING")
                .order_by(
                    Mt5BearishShadowOpportunityRecord.signal_timestamp.asc()
                )
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    def resolve(
        self,
        shadow_key: str,
        *,
        exit_timestamp: datetime,
        exit_price: float,
        gross_return: float,
        net_return: float,
        maximum_favorable_excursion: float,
        maximum_adverse_excursion: float,
        resolved_at: datetime,
    ) -> bool:
        with self.session_factory.begin() as session:
            record = session.get(
                Mt5BearishShadowOpportunityRecord, shadow_key
            )
            if record is None or record.status != "PENDING":
                return False
            record.status = "RESOLVED"
            record.exit_timestamp = exit_timestamp
            record.exit_price = exit_price
            record.gross_return = gross_return
            record.net_return = net_return
            record.maximum_favorable_excursion = maximum_favorable_excursion
            record.maximum_adverse_excursion = maximum_adverse_excursion
            record.favorable = net_return > 0
            record.resolved_at = resolved_at
        return True

    def summary(self, *, minimum_samples: int = 30) -> dict:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5BearishShadowOpportunityRecord)
            ).all()
        pending = sum(item.status == "PENDING" for item in records)
        resolved = [item for item in records if item.status == "RESOLVED"]
        returns = [
            float(item.net_return)
            for item in resolved
            if item.net_return is not None
        ]
        favorable = sum(value > 0 for value in returns)
        return {
            "pending": pending,
            "resolved": len(returns),
            "favorable": favorable,
            "favorable_rate": (
                favorable / len(returns) if returns else None
            ),
            "average_net_return": (
                sum(returns) / len(returns) if returns else None
            ),
            "profit_factor": _profit_factor(returns),
            "minimum_sample_reached": len(returns) >= minimum_samples,
            "minimum_resolved_samples": minimum_samples,
        }

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5BearishShadowOpportunityRecord)
                .order_by(
                    Mt5BearishShadowOpportunityRecord.signal_timestamp.desc()
                )
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    @staticmethod
    def _as_dict(item: Mt5BearishShadowOpportunityRecord) -> dict:
        return {
            "shadow_key": item.shadow_key,
            "symbol": item.symbol,
            "timeframe": item.timeframe,
            "signal_timestamp": item.signal_timestamp,
            "entry_price": item.entry_price,
            "bullish_score": item.bullish_score,
            "bearish_score": item.bearish_score,
            "quality_score": item.quality_score,
            "regime": item.regime,
            "reasons": list(item.reasons or []),
            "horizon_bars": item.horizon_bars,
            "estimated_cost_rate": item.estimated_cost_rate,
            "status": item.status,
            "exit_timestamp": item.exit_timestamp,
            "exit_price": item.exit_price,
            "gross_return": item.gross_return,
            "net_return": item.net_return,
            "maximum_favorable_excursion": (
                item.maximum_favorable_excursion
            ),
            "maximum_adverse_excursion": item.maximum_adverse_excursion,
            "favorable": item.favorable,
            "created_at": item.created_at,
            "resolved_at": item.resolved_at,
        }


class Mt5StagedLongSetupRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def active(self, symbol: str) -> dict | None:
        with self.session_factory() as session:
            record = session.scalar(
                select(Mt5StagedLongSetupRecord)
                .where(
                    Mt5StagedLongSetupRecord.symbol == symbol,
                    Mt5StagedLongSetupRecord.status == "ARMED",
                )
                .order_by(
                    Mt5StagedLongSetupRecord.confirmation_timestamp.desc()
                )
                .limit(1)
            )
        return self._as_dict(record) if record is not None else None

    def arm_if_missing(self, values: dict) -> bool:
        key = values["setup_key"]
        with self.session_factory.begin() as session:
            if session.get(Mt5StagedLongSetupRecord, key) is not None:
                return False
            session.add(Mt5StagedLongSetupRecord(**values))
        return True

    def finish(
        self,
        setup_key: str,
        *,
        status: str,
        reason: str,
    ) -> bool:
        if status not in {"CANCELLED", "EXPIRED"}:
            raise ValueError("Estado final de setup no permitido.")
        with self.session_factory.begin() as session:
            record = session.get(Mt5StagedLongSetupRecord, setup_key)
            if record is None or record.status != "ARMED":
                return False
            record.status = status
            record.cancel_reason = reason
        return True

    def trigger(
        self,
        setup_key: str,
        *,
        trigger_timestamp: datetime,
        triggered_at: datetime,
    ) -> bool:
        with self.session_factory.begin() as session:
            record = session.get(Mt5StagedLongSetupRecord, setup_key)
            if record is None or record.status != "ARMED":
                return False
            record.status = "TRIGGERED"
            record.trigger_timestamp = trigger_timestamp
            record.triggered_at = triggered_at
            record.cancel_reason = ""
        return True

    def summary(self) -> dict:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5StagedLongSetupRecord)
            ).all()
        return {
            "armed": sum(item.status == "ARMED" for item in records),
            "triggered": sum(
                item.status == "TRIGGERED" for item in records
            ),
            "expired": sum(item.status == "EXPIRED" for item in records),
            "cancelled": sum(
                item.status == "CANCELLED" for item in records
            ),
        }

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5StagedLongSetupRecord)
                .order_by(Mt5StagedLongSetupRecord.created_at.desc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    @staticmethod
    def _as_dict(item: Mt5StagedLongSetupRecord) -> dict:
        return {
            "setup_key": item.setup_key,
            "symbol": item.symbol,
            "confirmation_timestamp": item.confirmation_timestamp,
            "status": item.status,
            "armed_at": item.armed_at,
            "expires_at": item.expires_at,
            "trigger_timestamp": item.trigger_timestamp,
            "triggered_at": item.triggered_at,
            "cancel_reason": item.cancel_reason,
            "context": dict(item.context or {}),
            "created_at": item.created_at,
            "updated_at": item.updated_at,
        }


class Mt5StagedWindowComparisonRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def add_if_missing(self, values: dict) -> bool:
        key = values["setup_key"]
        with self.session_factory.begin() as session:
            if session.get(Mt5StagedWindowComparisonRecord, key) is not None:
                return False
            session.add(Mt5StagedWindowComparisonRecord(**values))
        return True

    def pending(self, limit: int = 500) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5StagedWindowComparisonRecord)
                .where(Mt5StagedWindowComparisonRecord.status == "PENDING")
                .order_by(
                    Mt5StagedWindowComparisonRecord.confirmation_timestamp.asc()
                )
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    def resolve(
        self,
        setup_key: str,
        *,
        baseline_triggered: bool,
        comparison_triggered: bool,
        resolved_at: datetime,
    ) -> bool:
        with self.session_factory.begin() as session:
            record = session.get(Mt5StagedWindowComparisonRecord, setup_key)
            if record is None or record.status != "PENDING":
                return False
            record.status = "RESOLVED"
            record.baseline_triggered = baseline_triggered
            record.comparison_triggered = comparison_triggered
            record.extra_trigger_in_comparison = (
                comparison_triggered and not baseline_triggered
            )
            record.resolved_at = resolved_at
        return True

    def summary(self) -> dict:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5StagedWindowComparisonRecord)
            ).all()
        resolved = [item for item in records if item.status == "RESOLVED"]
        return {
            "pending": sum(item.status == "PENDING" for item in records),
            "resolved": len(resolved),
            "baseline_triggered": sum(
                bool(item.baseline_triggered) for item in resolved
            ),
            "comparison_triggered": sum(
                bool(item.comparison_triggered) for item in resolved
            ),
            "extra_triggers": sum(
                bool(item.extra_trigger_in_comparison) for item in resolved
            ),
        }

    @staticmethod
    def _as_dict(item: Mt5StagedWindowComparisonRecord) -> dict:
        return {
            "setup_key": item.setup_key,
            "symbol": item.symbol,
            "confirmation_timestamp": item.confirmation_timestamp,
            "baseline_window_bars": item.baseline_window_bars,
            "comparison_window_bars": item.comparison_window_bars,
            "status": item.status,
            "baseline_triggered": item.baseline_triggered,
            "comparison_triggered": item.comparison_triggered,
            "extra_trigger_in_comparison": (
                item.extra_trigger_in_comparison
            ),
            "created_at": item.created_at,
            "resolved_at": item.resolved_at,
        }


class Mt5OpportunityFunnelRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def advance(self, values: dict) -> dict:
        key = values["funnel_key"]
        with self.session_factory.begin() as session:
            record = session.get(Mt5OpportunityFunnelRecord, key)
            if record is None:
                session.add(Mt5OpportunityFunnelRecord(**values))
                return {
                    "created": True,
                    "advanced": True,
                    "previous_rank": None,
                    "stage_rank": values["stage_rank"],
                }
            previous_rank = record.stage_rank
            record.observed_at = values["observed_at"]
            record.market_status = values["market_status"]
            if values["stage_rank"] >= record.stage_rank:
                record.stage = values["stage"]
                record.stage_rank = values["stage_rank"]
                record.blockers = list(values.get("blockers") or [])
                record.flags = dict(values.get("flags") or {})
            return {
                "created": False,
                "advanced": values["stage_rank"] > previous_rank,
                "previous_rank": previous_rank,
                "stage_rank": record.stage_rank,
            }

    def summary(self, *, since: datetime) -> dict:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5OpportunityFunnelRecord).where(
                    Mt5OpportunityFunnelRecord.observed_at >= since
                )
            ).all()
        stages = {
            1: "MARKET_LIVE",
            2: "CAPITAL_COMPATIBLE",
            3: "SCORE_READY",
            4: "TOP_DOWN_CONTEXT",
            5: "M15_CONFIRMED",
            6: "M5_TRIGGERED",
            7: "RISK_APPROVED",
            8: "ORDER_SUBMITTED",
        }
        blockers: dict[str, int] = {}
        for record in records:
            for blocker in record.blockers or []:
                blockers[blocker] = blockers.get(blocker, 0) + 1
        return {
            "unique_opportunities": len(records),
            "reached": {
                stage: sum(item.stage_rank >= rank for item in records)
                for rank, stage in stages.items()
            },
            "blocked_by": dict(
                sorted(
                    blockers.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            ),
        }

    def recent(self, limit: int = 30) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(Mt5OpportunityFunnelRecord)
                .order_by(Mt5OpportunityFunnelRecord.updated_at.desc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    @staticmethod
    def _as_dict(item: Mt5OpportunityFunnelRecord) -> dict:
        return {
            "funnel_key": item.funnel_key,
            "symbol": item.symbol,
            "category": item.category,
            "timeframe": item.timeframe,
            "signal_timestamp": item.signal_timestamp,
            "observed_at": item.observed_at,
            "market_status": item.market_status,
            "stage": item.stage,
            "stage_rank": item.stage_rank,
            "blockers": list(item.blockers or []),
            "flags": dict(item.flags or {}),
            "updated_at": item.updated_at,
        }


class Mt5OpportunityValidationSnapshotRepository:
    SNAPSHOT_KEY = "latest"

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def save(self, payload: dict) -> None:
        safe_payload = to_json_compatible(payload)
        generated_at = payload["generated_at"]
        data_cutoff = payload.get("data_cutoff_at")
        with self.session_factory.begin() as session:
            record = session.get(
                Mt5OpportunityValidationSnapshotRecord,
                self.SNAPSHOT_KEY,
            )
            if record is None:
                session.add(
                    Mt5OpportunityValidationSnapshotRecord(
                        snapshot_key=self.SNAPSHOT_KEY,
                        generated_at=generated_at,
                        data_cutoff_at=data_cutoff,
                        source_samples=int(payload.get("source_samples", 0)),
                        overall_status=str(
                            payload.get("overall_status", "INSUFFICIENT")
                        ),
                        payload=safe_payload,
                    )
                )
                return
            record.generated_at = generated_at
            record.data_cutoff_at = data_cutoff
            record.source_samples = int(payload.get("source_samples", 0))
            record.overall_status = str(
                payload.get("overall_status", "INSUFFICIENT")
            )
            record.payload = safe_payload

    def latest(self) -> dict | None:
        with self.session_factory() as session:
            record = session.get(
                Mt5OpportunityValidationSnapshotRecord,
                self.SNAPSHOT_KEY,
            )
        if record is None:
            return None
        return {
            "generated_at": record.generated_at,
            "data_cutoff_at": record.data_cutoff_at,
            "source_samples": record.source_samples,
            "overall_status": record.overall_status,
            "payload": dict(record.payload or {}),
        }


class MobileNotificationRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session_factory = session_factory

    def enqueue(
        self,
        *,
        event_key: str,
        event_type: str,
        title: str,
        body: str,
        priority: str = "normal",
        now: datetime | None = None,
    ) -> int:
        now = now or datetime.now(timezone.utc)
        with self.session_factory.begin() as session:
            existing = session.scalar(
                select(MobileNotificationRecord).where(
                    MobileNotificationRecord.event_key == event_key
                )
            )
            if existing is not None:
                return existing.id
            record = MobileNotificationRecord(
                event_key=event_key,
                event_type=event_type,
                title=title,
                body=body,
                priority=priority,
                created_at=now,
                next_attempt_at=now,
            )
            session.add(record)
            session.flush()
            return record.id

    def due(
        self, now: datetime | None = None, limit: int = 20
    ) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        with self.session_factory() as session:
            records = session.scalars(
                select(MobileNotificationRecord)
                .where(
                    MobileNotificationRecord.status == "PENDING",
                    MobileNotificationRecord.next_attempt_at <= now,
                )
                .order_by(MobileNotificationRecord.created_at.asc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    def mark_sent(
        self,
        notification_id: int,
        external_message_id: str | None,
        now: datetime | None = None,
    ) -> None:
        with self.session_factory.begin() as session:
            record = session.get(MobileNotificationRecord, notification_id)
            if record is None or record.status == "SENT":
                return
            record.status = "SENT"
            record.attempts += 1
            record.last_error = ""
            record.external_message_id = external_message_id
            record.sent_at = now or datetime.now(timezone.utc)

    def mark_failed_attempt(
        self,
        notification_id: int,
        error: str,
        *,
        maximum_attempts: int,
        now: datetime | None = None,
    ) -> None:
        now = now or datetime.now(timezone.utc)
        with self.session_factory.begin() as session:
            record = session.get(MobileNotificationRecord, notification_id)
            if record is None or record.status == "SENT":
                return
            record.attempts += 1
            record.last_error = error
            if record.attempts >= maximum_attempts:
                record.status = "FAILED"
            else:
                delay_seconds = min(900, 30 * (2 ** (record.attempts - 1)))
                record.next_attempt_at = now + timedelta(seconds=delay_seconds)

    def last_for_type(self, event_type: str) -> dict | None:
        with self.session_factory() as session:
            record = session.scalar(
                select(MobileNotificationRecord)
                .where(MobileNotificationRecord.event_type == event_type)
                .order_by(MobileNotificationRecord.created_at.desc())
                .limit(1)
            )
        return self._as_dict(record) if record is not None else None

    def recent(self, limit: int = 20) -> list[dict]:
        with self.session_factory() as session:
            records = session.scalars(
                select(MobileNotificationRecord)
                .order_by(MobileNotificationRecord.created_at.desc())
                .limit(limit)
            ).all()
        return [self._as_dict(item) for item in records]

    @staticmethod
    def _as_dict(item: MobileNotificationRecord) -> dict:
        return {
            "id": item.id,
            "event_key": item.event_key,
            "event_type": item.event_type,
            "title": item.title,
            "body": item.body,
            "priority": item.priority,
            "status": item.status,
            "attempts": item.attempts,
            "last_error": item.last_error,
            "external_message_id": item.external_message_id,
            "created_at": item.created_at,
            "next_attempt_at": item.next_attempt_at,
            "sent_at": item.sent_at,
        }


def _profit_factor(values: list[float]) -> float | None:
    gains = sum(value for value in values if value > 0)
    losses = abs(sum(value for value in values if value < 0))
    if losses <= 0:
        return None
    return gains / losses


def _performance_summary(values: list[float]) -> dict:
    favorable = sum(value > 0 for value in values)
    return {
        "samples": len(values),
        "favorable": favorable,
        "favorable_rate": favorable / len(values) if values else None,
        "average_net_return": (
            sum(values) / len(values) if values else None
        ),
        "profit_factor": _profit_factor(values),
    }


def _cycle_action_text(action: str) -> str:
    return {
        "LOCKED": "Automático bloqueado; no se evaluaron entradas.",
        "HOLD": "Mercados evaluados; no existe una operación viable.",
        "DUPLICATE_BAR": "La señal de esta vela ya fue procesada.",
        "CAPITAL_BLOCKED": (
            "La señal fue bloqueada porque el lote mínimo no cabe en el "
            "capital permitido."
        ),
        "SUBMITTED": "Compra demo enviada.",
        "POSITION_OPEN": "Existe una posición; no se abrió otra.",
        "POSITION_MONITORED": "Posición revisada; no fue necesario modificarla.",
        "STOP_RAISED": "Stop protector elevado.",
        "LONG_CLOSED": "Compra cerrada por señal contraria.",
        "POSITION_CLOSED_REMOTE": "MT5 confirmó el cierre de la compra.",
        "NO_POSITION": "No existe una posición abierta.",
        "BLOCKED": "La operación candidata fue bloqueada por seguridad.",
        "DAILY_LIMIT": "Límite diario alcanzado.",
        "ASSISTANCE_REQUIRED": "Se requiere ayuda humana.",
        "AUTHORIZATION_EXPIRED": "La autorización automática demo caducó.",
        "CONNECTION_RETRY": "MT5 desconectado; reintento seguro pendiente.",
        "PREORDER_RETRY": (
            "Falló el análisis antes de preparar una orden; reintento seguro "
            "pendiente."
        ),
        "CONNECTION_RECOVERED": "Conexión MT5 recuperada y validada.",
        "ERROR": "El ciclo terminó con un error seguro.",
    }.get(action, f"Ciclo completado con resultado {action}.")
