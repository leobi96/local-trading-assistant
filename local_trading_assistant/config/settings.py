from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default_settings.yaml"


class IndicatorSettings(BaseModel):
    ema_fast: int = Field(gt=1)
    ema_slow: int = Field(gt=2)
    rsi_period: int = Field(gt=1)
    macd_fast: int = Field(gt=1)
    macd_slow: int = Field(gt=2)
    macd_signal: int = Field(gt=1)
    atr_period: int = Field(gt=1)
    volume_period: int = Field(gt=1)

    @field_validator("ema_slow")
    @classmethod
    def slow_ema_exceeds_fast(cls, value: int, info) -> int:
        fast = info.data.get("ema_fast")
        if fast is not None and value <= fast:
            raise ValueError("ema_slow debe ser mayor que ema_fast")
        return value

    @field_validator("macd_slow")
    @classmethod
    def slow_macd_exceeds_fast(cls, value: int, info) -> int:
        fast = info.data.get("macd_fast")
        if fast is not None and value <= fast:
            raise ValueError("macd_slow debe ser mayor que macd_fast")
        return value


class ScoreWeights(BaseModel):
    ema_trend: float = Field(ge=0)
    macd: float = Field(ge=0)
    rsi: float = Field(ge=0)
    price_above_ema: float = Field(ge=0)
    volume: float = Field(ge=0)
    higher_timeframe: float = Field(ge=0)

    @field_validator("higher_timeframe")
    @classmethod
    def weights_total_one_hundred(cls, value: float, info) -> float:
        total = value + sum(float(v) for v in info.data.values())
        if abs(total - 100.0) > 0.001:
            raise ValueError("Los pesos de puntuación deben sumar 100")
        return value


class StrategySettings(BaseModel):
    minimum_buy_score: float = Field(ge=0, le=100)
    minimum_sell_score: float = Field(ge=0, le=100)
    rsi_favorable_min: float = Field(ge=0, le=100)
    rsi_favorable_max: float = Field(ge=0, le=100)
    rsi_extreme_high: float = Field(ge=0, le=100)
    abnormal_candle_atr_multiple: float = Field(gt=0)
    minimum_volume_ratio: float = Field(ge=0)
    maximum_data_age_seconds: dict[str, int]
    indicators: IndicatorSettings
    weights: ScoreWeights


class DatabaseSettings(BaseModel):
    url: str
    echo: bool = False


class BacktestSettings(BaseModel):
    initial_capital: float = Field(default=1000, gt=0)
    commission_rate: float = Field(default=0.001, ge=0, lt=0.1)
    slippage_rate: float = Field(default=0.0005, ge=0, lt=0.1)
    capital_fraction: float = Field(default=0.25, gt=0, le=0.25)
    development_fraction: float = Field(default=0.60, gt=0, lt=1)
    validation_fraction: float = Field(default=0.20, gt=0, lt=1)
    out_of_sample_fraction: float = Field(default=0.20, gt=0, lt=1)

    @field_validator("out_of_sample_fraction")
    @classmethod
    def split_fractions_total_one(cls, value: float, info) -> float:
        total = value + float(info.data.get("development_fraction", 0))
        total += float(info.data.get("validation_fraction", 0))
        if abs(total - 1.0) > 0.0001:
            raise ValueError("Los periodos del backtest deben sumar 1")
        return value


class RiskSettings(BaseModel):
    risk_per_trade: float = Field(default=0.005, gt=0, le=0.005)
    maximum_daily_loss: float = Field(default=0.02, gt=0, le=0.02)
    maximum_capital_fraction: float = Field(default=0.25, gt=0, le=0.25)
    maximum_open_positions: int = Field(default=1, ge=1, le=1)
    cooldown_minutes: int = Field(default=30, ge=0)
    maximum_consecutive_losses: int = Field(default=3, ge=1, le=3)
    stop_method: Literal["atr", "fixed"] = "atr"
    stop_atr_multiple: float = Field(default=1.5, gt=0)
    fixed_stop_percentage: float = Field(default=0.02, gt=0, lt=1)
    reward_risk_ratio: float = Field(default=1.5, ge=1.5)
    trailing_activation_r: float = Field(default=1.0, ge=1.0)
    maximum_spread_rate: float = Field(default=0.005, ge=0, lt=0.1)


class PaperSettings(BaseModel):
    initial_capital: float = Field(default=1000, ge=10)
    commission_rate: float = Field(default=0.001, ge=0, lt=0.1)
    slippage_rate: float = Field(default=0.0005, ge=0, lt=0.1)
    rejection_probability: float = Field(default=0, ge=0, le=1)
    quote_currency: str = "USDT"
    default_minimum_amount: float = Field(default=0.00001, gt=0)
    default_minimum_cost: float = Field(default=5, gt=0)
    default_amount_precision: int = Field(default=8, ge=0, le=18)
    default_price_precision: int = Field(default=2, ge=0, le=18)


class SandboxSettings(BaseModel):
    enabled: bool = False
    exchange_id: str = "binance"
    symbol: str = "BTC/USDT"
    maximum_test_order_quote: float = Field(default=25, gt=0)
    safe_query_retries: int = Field(default=3, ge=1, le=5)
    allow_withdrawals: Literal[False] = False


class AssistedSettings(BaseModel):
    enabled: bool = False
    environment: Literal["sandbox"] = "sandbox"
    proposal_expiry_minutes: int = Field(default=5, ge=1, le=30)
    maximum_price_deviation_rate: float = Field(default=0.005, gt=0, le=0.02)


class AutomaticSettings(BaseModel):
    enabled: bool = False
    environment: Literal["sandbox"] = "sandbox"
    tests_approved: bool = False
    maximum_allowed_drawdown: float = Field(default=0.10, gt=0, le=0.25)
    cycle_cooldown_seconds: int = Field(default=60, ge=10, le=3600)
    unlock_timeout_minutes: int = Field(default=15, ge=1, le=60)


class Mt5Settings(BaseModel):
    enabled: bool = False
    read_only: Literal[True] = True
    require_demo: Literal[True] = True
    demo_execution_enabled: bool = False
    allow_real_trading: Literal[False] = False
    terminal_path: str | None = None
    symbol: str = "BTCUSD"
    demo_operating_capital: float | None = Field(default=None, ge=10)
    poll_seconds: int = Field(default=60, ge=15, le=3600)
    proposal_expiry_minutes: int = Field(default=5, ge=1, le=30)
    maximum_notional_fraction: float = Field(default=0.25, gt=0, le=0.25)
    maximum_margin_fraction: float = Field(default=0.25, gt=0, le=0.25)
    deviation_points: int = Field(default=20, ge=0, le=100)
    magic_number: int = Field(default=26072301, gt=0)
    maximum_server_clock_offset_hours: float = Field(
        default=14, gt=0, le=14
    )
    clock_sync_tolerance_seconds: int = Field(default=120, ge=10, le=300)
    maximum_symbol_tick_age_seconds: int = Field(
        default=180, ge=30, le=900
    )
    future_bar_tolerance_seconds: int = Field(default=60, ge=0, le=300)


class NotificationSettings(BaseModel):
    enabled: bool = False
    minimum_buy_score: float = Field(default=75, ge=0, le=100)
    cooldown_minutes: int = Field(default=15, ge=1, le=1440)
    telegram_enabled: bool = False
    telegram_api_base: str = "https://api.telegram.org"
    telegram_timeout_seconds: int = Field(default=10, ge=3, le=30)
    telegram_max_attempts: int = Field(default=5, ge=1, le=10)
    telegram_heartbeat_minutes: int = Field(default=60, ge=15, le=1440)
    review_url: str = (
        "http://127.0.0.1:8501/?section=Modo%20F%C3%A1cil"
    )

    @field_validator("review_url")
    @classmethod
    def review_url_must_remain_local(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
            raise ValueError("La URL de notificación debe usar http://127.0.0.1")
        return value

    @field_validator("telegram_api_base")
    @classmethod
    def telegram_api_must_be_official(cls, value: str) -> str:
        if value.rstrip("/") != "https://api.telegram.org":
            raise ValueError(
                "Telegram solo puede conectarse a https://api.telegram.org"
            )
        return value.rstrip("/")


class ProfessionalWeights(BaseModel):
    trend: float = Field(default=25, ge=0)
    momentum: float = Field(default=20, ge=0)
    trend_strength: float = Field(default=15, ge=0)
    higher_timeframe: float = Field(default=15, ge=0)
    market_structure: float = Field(default=10, ge=0)
    stochastic: float = Field(default=5, ge=0)
    participation: float = Field(default=5, ge=0)
    candle_confirmation: float = Field(default=5, ge=0)

    @field_validator("candle_confirmation")
    @classmethod
    def total_must_equal_one_hundred(cls, value: float, info) -> float:
        if abs(value + sum(float(v) for v in info.data.values()) - 100) > 0.001:
            raise ValueError("Los pesos profesionales deben sumar 100")
        return value


class CandlestickPatternSettings(BaseModel):
    enabled: bool = True
    trend_lookback: int = Field(default=5, ge=3, le=20)
    minimum_trend_change_rate: float = Field(default=0.001, ge=0, le=0.1)
    atr_period: int = Field(default=14, ge=5, le=50)
    volume_period: int = Field(default=20, ge=5, le=100)
    small_body_ratio: float = Field(default=0.35, gt=0, lt=0.6)
    long_body_ratio: float = Field(default=0.60, gt=0.4, lt=1)
    marubozu_body_ratio: float = Field(default=0.80, gt=0.6, le=1)
    minimum_wick_body_ratio: float = Field(default=2.0, ge=1.5, le=5)
    maximum_opposite_wick_body_ratio: float = Field(default=0.75, ge=0, le=1.5)
    harami_body_fraction: float = Field(default=0.60, gt=0, lt=1)
    tweezer_atr_tolerance: float = Field(default=0.10, gt=0, le=0.5)
    minimum_strength: float = Field(default=65, ge=50, le=100)


class PatternPerformanceSettings(BaseModel):
    enabled: bool = True
    horizon_bars: int = Field(default=5, ge=1, le=20)
    minimum_samples: int = Field(default=3, ge=2, le=100)
    minimum_win_rate: float = Field(default=0.50, ge=0, le=1)
    minimum_expectancy: float = Field(default=0.0, ge=-0.1, le=0.1)
    estimated_round_trip_cost_rate: float = Field(
        default=0.0004, ge=0, le=0.02
    )


class MultiTimeframeSettings(BaseModel):
    enabled: bool = True
    require_for_automatic_buy: bool = True
    staged_confirmation_enabled: bool = True
    staged_confirmation_valid_bars: int = Field(default=3, ge=1, le=8)
    staged_comparison_window_bars: int = Field(default=4, ge=2, le=12)
    zone_lookback: int = Field(default=20, ge=10, le=100)
    zone_atr_period: int = Field(default=14, ge=5, le=50)
    zone_proximity_atr: float = Field(default=1.0, gt=0, le=3)
    structure_window: int = Field(default=5, ge=3, le=20)
    confirmation_breakout_bars: int = Field(default=3, ge=2, le=10)
    entry_breakout_bars: int = Field(default=3, ge=2, le=10)


class ProfessionalAnalysisSettings(BaseModel):
    enabled: bool = True
    watchlist: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "forex": [
                "AUDCAD",
                "AUDCHF",
                "AUDJPY",
                "AUDNZD",
                "AUDSGD",
                "AUDUSD",
                "CADCHF",
                "CADJPY",
                "CADSGD",
                "EURGBP",
                "EURJPY",
                "EURUSD",
                "GBPJPY",
                "GBPUSD",
                "NZDCAD",
                "NZDCHF",
                "NZDJPY",
                "NZDUSD",
                "USDCAD",
                "USDCHF",
                "USDJPY",
            ],
            "metales": ["XAUUSD", "XAGUSD"],
            "mercados_cash": [
                "AUS200",
                "EU50",
                "HK50",
                "SGFREE",
                "UKOIL",
                "US2000",
                "USOIL",
                "US500",
                "US30",
            ],
            "cripto_cfd": [
                "AAVE-USD",
                "ADAUSD",
                "AVAX-USD",
                "BAT-USD",
                "BCH-JPY",
                "BCHUSD",
                "BNB-USD",
                "BTC-JPY",
                "BTCUSD",
                "COMP-USD",
                "CRV-USD",
                "DOGUSD",
                "DOTUSD",
                "ETH-JPY",
                "ETHUSD",
                "KSM-USD",
                "LNKUSD",
                "LRC-USD",
                "LTC-JPY",
                "LTCUSD",
                "MANA-USD",
                "SAND-USD",
                "SOL-USD",
                "SUSHI-USD",
                "UNI-USD",
                "XLMUSD",
                "XRP-JPY",
                "XRPUSD",
                "XTZ-USD",
            ],
        }
    )
    adx_period: int = Field(default=14, ge=5, le=50)
    adx_trend_threshold: float = Field(default=25, ge=10, le=60)
    bollinger_period: int = Field(default=20, ge=10, le=100)
    bollinger_std: float = Field(default=2, gt=0, le=4)
    stochastic_period: int = Field(default=14, ge=5, le=50)
    structure_window: int = Field(default=20, ge=10, le=100)
    volatility_window: int = Field(default=20, ge=10, le=100)
    high_volatility_multiple: float = Field(default=1.5, ge=1, le=5)
    minimum_quality_score: float = Field(default=70, ge=0, le=100)
    signal_threshold: float = Field(default=70, ge=50, le=100)
    minimum_directional_edge: float = Field(default=15, ge=0, le=50)
    weights: ProfessionalWeights = Field(default_factory=ProfessionalWeights)
    candlestick_patterns: CandlestickPatternSettings = Field(
        default_factory=CandlestickPatternSettings
    )
    pattern_performance: PatternPerformanceSettings = Field(
        default_factory=PatternPerformanceSettings
    )
    multi_timeframe: MultiTimeframeSettings = Field(
        default_factory=MultiTimeframeSettings
    )


class Mt5AutomaticSettings(BaseModel):
    enabled: bool = True
    environment: Literal["demo"] = "demo"
    allow_real_trading: Literal[False] = False
    require_manual_unlock: Literal[True] = True
    scan_interval_seconds: int = Field(default=60, ge=15, le=3600)
    unlock_timeout_minutes: int = Field(default=480, ge=5, le=10080)
    maximum_entries_per_day: int = Field(default=3, ge=1, le=10)
    maximum_consecutive_preorder_errors: int = Field(
        default=3, ge=1, le=10
    )
    minimum_signal_score: float = Field(default=70, ge=50, le=100)
    minimum_quality_score: float = Field(default=70, ge=50, le=100)


class Mt5ShadowEvaluationSettings(BaseModel):
    enabled: bool = True
    minimum_bullish_score: float = Field(default=55, ge=0, le=100)
    minimum_quality_score: float = Field(default=70, ge=0, le=100)
    horizon_bars: int = Field(default=4, ge=1, le=20)
    estimated_round_trip_cost_rate: float = Field(
        default=0.0004, ge=0, le=0.02
    )
    maximum_candidates_per_cycle: int = Field(default=5, ge=1, le=20)
    minimum_resolved_samples: int = Field(default=30, ge=10, le=1000)


class Mt5BearishShadowSettings(BaseModel):
    enabled: bool = True
    minimum_bearish_score: float = Field(default=55, ge=0, le=100)
    minimum_quality_score: float = Field(default=70, ge=0, le=100)
    horizon_bars: int = Field(default=4, ge=1, le=20)
    estimated_round_trip_cost_rate: float = Field(
        default=0.0004, ge=0, le=0.02
    )
    maximum_candidates_per_cycle: int = Field(default=5, ge=1, le=20)
    minimum_resolved_samples: int = Field(default=30, ge=10, le=1000)


class Mt5ExecutionUniverseSettings(BaseModel):
    enabled: bool = True
    use_evidence_for_ranking: bool = True
    minimum_resolved_samples: int = Field(default=30, ge=10, le=1000)
    minimum_profit_factor: float = Field(default=1.0, ge=0, le=10)
    minimum_average_net_return: float = Field(
        default=0.0, ge=-0.1, le=0.1
    )
    block_negative_evidence: Literal[False] = False


class Mt5MarketUniverseSettings(BaseModel):
    """Selección dinámica y acotada de mercados MT5 aptos para la cuenta."""

    enabled: Literal[True] = True
    maximum_scanned_symbols: int = Field(default=12, ge=4, le=40)
    allowed_path_fragments: list[str] = Field(
        default=[
            "ROW_STANDARD_FX",
            "ROW_STANDARD_METALS",
            "ROW_CASH",
            "ROW_CRYPTO",
        ],
        min_length=1,
    )
    forbidden_path_fragments: list[str] = Field(
        default=["ROW_FUTURES"], min_length=1
    )
    category_limits: dict[str, int] = Field(
        default={
            "forex": 5,
            "mercados_cash": 3,
            "cripto_cfd": 4,
            "metales": 0,
        }
    )

    @field_validator("category_limits")
    @classmethod
    def validate_category_limits(cls, value: dict[str, int]):
        if not value or any(int(limit) < 0 for limit in value.values()):
            raise ValueError("Los cupos de mercado no pueden ser negativos.")
        return value


class Mt5OpportunityFunnelSettings(BaseModel):
    enabled: bool = True
    crypto_always_open: bool = True
    weekly_close_weekday_utc: int = Field(default=4, ge=0, le=6)
    weekly_close_hour_utc: int = Field(default=21, ge=0, le=23)
    weekly_open_weekday_utc: int = Field(default=6, ge=0, le=6)
    weekly_open_hour_utc: int = Field(default=21, ge=0, le=23)
    low_coverage_warning_ratio: float = Field(
        default=0.50, gt=0, le=1
    )
    daily_report_hour_local: int = Field(default=18, ge=0, le=23)


class Mt5OpportunityEvidenceSettings(BaseModel):
    enabled: bool = True
    lookback_days: int = Field(default=90, ge=7, le=730)
    minimum_total_samples: int = Field(default=50, ge=20, le=5000)
    minimum_group_samples: int = Field(default=20, ge=10, le=1000)
    maximum_rows_per_group: int = Field(default=12, ge=3, le=50)
    confidence_level: float = Field(default=0.95, ge=0.90, le=0.99)
    asia_end_hour_utc: int = Field(default=7, ge=1, le=11)
    london_end_hour_utc: int = Field(default=12, ge=8, le=15)
    overlap_end_hour_utc: int = Field(default=16, ge=13, le=19)
    new_york_end_hour_utc: int = Field(default=21, ge=17, le=23)

    @model_validator(mode="after")
    def validate_session_boundaries(self):
        boundaries = (
            self.asia_end_hour_utc,
            self.london_end_hour_utc,
            self.overlap_end_hour_utc,
            self.new_york_end_hour_utc,
        )
        if tuple(sorted(boundaries)) != boundaries or len(set(boundaries)) != 4:
            raise ValueError(
                "Las ventanas UTC deben terminar en orden: Asia, Londres, "
                "solapamiento y Nueva York."
            )
        return self


class Mt5OpportunityValidationSettings(BaseModel):
    enabled: bool = True
    observational_only: Literal[True] = True
    automatic_apply_filters: Literal[False] = False
    refresh_minutes: int = Field(default=15, ge=5, le=1440)
    lookback_days: int = Field(default=180, ge=30, le=730)
    development_fraction: float = Field(default=0.60, gt=0, lt=1)
    validation_fraction: float = Field(default=0.20, gt=0, lt=1)
    out_of_sample_fraction: float = Field(default=0.20, gt=0, lt=1)
    minimum_combination_samples: int = Field(default=30, ge=20, le=5000)
    minimum_segment_samples: int = Field(default=5, ge=3, le=500)
    minimum_profit_factor: float = Field(default=1.10, ge=1, le=5)
    cost_stress_multipliers: list[float] = Field(
        default=[1.0, 1.5, 2.0], min_length=3, max_length=3
    )
    walk_forward_folds: int = Field(default=3, ge=2, le=10)
    minimum_walk_forward_pass_rate: float = Field(
        default=0.67, ge=0.5, le=1
    )
    maximum_combinations: int = Field(default=100, ge=10, le=500)

    @field_validator("out_of_sample_fraction")
    @classmethod
    def validate_validation_fractions(cls, value, info):
        total = float(info.data.get("development_fraction", 0))
        total += float(info.data.get("validation_fraction", 0))
        total += float(value)
        if abs(total - 1.0) > 1e-9:
            raise ValueError(
                "Desarrollo, validación y fuera de muestra deben sumar 1."
            )
        return value

    @field_validator("cost_stress_multipliers")
    @classmethod
    def validate_cost_stress_multipliers(cls, value):
        if value[0] != 1.0 or value != sorted(value) or len(set(value)) != 3:
            raise ValueError(
                "Los multiplicadores deben ser tres valores crecientes y "
                "comenzar en 1.0."
            )
        return value


class Mt5PositionManagementSettings(BaseModel):
    enabled: bool = True
    break_even_activation_r: float = Field(default=1.0, ge=1.0, le=3.0)
    trailing_atr_multiple: float = Field(default=1.5, gt=0, le=5)
    minimum_stop_improvement_points: int = Field(default=2, ge=1, le=100)
    opposite_signal_score: float = Field(default=70, ge=50, le=100)
    opposite_signal_quality: float = Field(default=70, ge=50, le=100)
    allow_short_entries: Literal[False] = False


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LTA_",
        env_nested_delimiter="__",
        yaml_file=str(DEFAULT_CONFIG_PATH),
        yaml_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Local Trading Assistant"
    environment: Literal["development", "production", "test"] = "development"
    host: Literal["127.0.0.1"] = "127.0.0.1"
    port: int = Field(default=8501, ge=1024, le=65535)
    mode: Literal["observer", "paper", "assisted", "automatic"] = "paper"
    live_trading: bool = False
    exchange_id: str = "kraken"
    symbols: list[str] = ["BTC/USDT", "ETH/USDT"]
    timeframes: list[Literal["15m", "1h"]] = ["15m", "1h"]
    default_symbol: str = "BTC/USDT"
    default_timeframe: Literal["15m", "1h"] = "15m"
    candle_limit: int = Field(default=300, ge=100, le=1000)
    timezone: str = "America/Guatemala"
    database: DatabaseSettings
    strategy: StrategySettings
    backtest: BacktestSettings
    risk: RiskSettings
    paper: PaperSettings
    sandbox: SandboxSettings
    assisted: AssistedSettings
    automatic: AutomaticSettings
    mt5: Mt5Settings
    notifications: NotificationSettings
    professional: ProfessionalAnalysisSettings
    mt5_automatic: Mt5AutomaticSettings
    mt5_shadow: Mt5ShadowEvaluationSettings
    mt5_bearish_shadow: Mt5BearishShadowSettings
    mt5_execution_universe: Mt5ExecutionUniverseSettings
    mt5_market_universe: Mt5MarketUniverseSettings
    mt5_opportunity_funnel: Mt5OpportunityFunnelSettings
    mt5_opportunity_evidence: Mt5OpportunityEvidenceSettings
    mt5_opportunity_validation: Mt5OpportunityValidationSettings
    mt5_position_management: Mt5PositionManagementSettings

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            YamlConfigSettingsSource(settings_cls),
            dotenv_settings,
            file_secret_settings,
        )

    @classmethod
    def from_yaml(cls, path: Path = DEFAULT_CONFIG_PATH) -> "AppSettings":
        if path != DEFAULT_CONFIG_PATH:
            with path.open("r", encoding="utf-8") as handle:
                return cls(**yaml.safe_load(handle))
        return cls()


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings()
