import pytest
from pydantic import ValidationError

from local_trading_assistant.config.settings import AppSettings


def test_real_trading_is_impossible_and_paper_is_default(settings):
    assert settings.live_trading is False
    assert settings.mode == "paper"
    assert settings.host == "127.0.0.1"


def test_scoring_weights_total_one_hundred(settings):
    assert sum(settings.strategy.weights.model_dump().values()) == 100


def test_environment_can_override_safe_setting(monkeypatch):
    monkeypatch.setenv("LTA_EXCHANGE_ID", "coinbase")
    assert AppSettings().exchange_id == "coinbase"


def test_live_trading_flag_alone_cannot_enable_automatic_mode(monkeypatch):
    monkeypatch.setenv("LTA_LIVE_TRADING", "true")
    configured = AppSettings()
    assert configured.live_trading is True
    assert configured.automatic.enabled is False
    assert configured.automatic.environment == "sandbox"


def test_sandbox_and_withdrawals_are_safe_by_default(settings):
    assert settings.sandbox.enabled is False
    assert settings.sandbox.allow_withdrawals is False


def test_withdrawal_permission_cannot_be_enabled(monkeypatch):
    monkeypatch.setenv("LTA_SANDBOX__ALLOW_WITHDRAWALS", "true")
    with pytest.raises(ValidationError):
        AppSettings()


def test_assisted_mode_is_sandbox_only_and_disabled_by_default(settings):
    assert settings.assisted.enabled is False
    assert settings.assisted.environment == "sandbox"
    assert settings.live_trading is False


def test_mt5_real_and_demo_execution_are_safe_in_local_configuration(settings):
    assert settings.mt5.require_demo is True
    assert settings.mt5.allow_real_trading is False


def test_mt5_real_trading_cannot_be_enabled(monkeypatch):
    monkeypatch.setenv("LTA_MT5__ALLOW_REAL_TRADING", "true")
    with pytest.raises(ValidationError):
        AppSettings()


def test_mt5_automatic_real_trading_cannot_be_enabled(monkeypatch):
    monkeypatch.setenv("LTA_MT5_AUTOMATIC__ALLOW_REAL_TRADING", "true")
    with pytest.raises(ValidationError):
        AppSettings()


def test_pattern_evidence_requires_more_than_one_sample(monkeypatch):
    monkeypatch.setenv(
        "LTA_PROFESSIONAL__PATTERN_PERFORMANCE__MINIMUM_SAMPLES", "1"
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_easy_mode_notification_remains_local(settings):
    assert settings.notifications.review_url.startswith(
        "http://127.0.0.1:8501/"
    )
    assert "Modo%20F%C3%A1cil" in settings.notifications.review_url


def test_mt5_demo_operating_capital_is_fifty_thousand_dollars(settings):
    assert settings.mt5.demo_operating_capital == 50000
    assert (
        settings.mt5.demo_operating_capital
        * settings.risk.risk_per_trade
        == 250
    )
    assert settings.mt5_automatic.unlock_timeout_minutes == 10080


def test_mt5_position_management_never_allows_short_entries(monkeypatch):
    monkeypatch.setenv(
        "LTA_MT5_POSITION_MANAGEMENT__ALLOW_SHORT_ENTRIES", "true"
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_mt5_automatic_updates_each_minute(settings):
    assert settings.mt5_automatic.scan_interval_seconds == 60
    assert settings.mt5_automatic.maximum_consecutive_preorder_errors == 3
    assert settings.mt5.proposal_expiry_minutes == 30
    assert settings.mt5.maximum_symbol_tick_age_seconds == 180


def test_mt5_shadow_lab_is_observational_and_requires_a_sample(settings):
    configured = settings.mt5_shadow
    assert configured.enabled is True
    assert configured.horizon_bars == 4
    assert configured.minimum_resolved_samples == 30
    assert configured.minimum_bullish_score < (
        settings.mt5_automatic.minimum_signal_score
    )


def test_phase25_labs_cannot_enable_short_execution(settings, monkeypatch):
    bearish = settings.mt5_bearish_shadow
    universe = settings.mt5_execution_universe
    assert bearish.enabled is True
    assert bearish.minimum_resolved_samples == 30
    assert universe.block_negative_evidence is False
    assert universe.minimum_resolved_samples == 30

    monkeypatch.setenv(
        "LTA_MT5_EXECUTION_UNIVERSE__BLOCK_NEGATIVE_EVIDENCE", "true"
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_phase27_funnel_is_enabled_without_changing_risk(settings):
    configured = settings.mt5_opportunity_funnel
    assert configured.enabled is True
    assert configured.crypto_always_open is True
    assert configured.low_coverage_warning_ratio == 0.5
    assert configured.daily_report_hour_local == 18
    assert settings.mt5.maximum_notional_fraction == 0.25


def test_phase28_evidence_is_observational_and_requires_samples(settings):
    configured = settings.mt5_opportunity_evidence
    assert configured.enabled is True
    assert configured.minimum_total_samples == 50
    assert configured.minimum_group_samples == 20
    assert configured.lookback_days == 90
    assert settings.mt5.maximum_notional_fraction == 0.25
    assert settings.mt5_position_management.allow_short_entries is False
    assert settings.mt5.allow_real_trading is False


def test_phase28_rejects_overlapping_session_boundaries(monkeypatch):
    monkeypatch.setenv(
        "LTA_MT5_OPPORTUNITY_EVIDENCE__ASIA_END_HOUR_UTC", "10"
    )
    monkeypatch.setenv(
        "LTA_MT5_OPPORTUNITY_EVIDENCE__LONDON_END_HOUR_UTC", "9"
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_phase29_validation_cannot_apply_filters_automatically(
    settings, monkeypatch
):
    configured = settings.mt5_opportunity_validation
    assert configured.enabled is True
    assert configured.observational_only is True
    assert configured.automatic_apply_filters is False
    assert configured.development_fraction == 0.60
    assert configured.validation_fraction == 0.20
    assert configured.out_of_sample_fraction == 0.20
    assert configured.cost_stress_multipliers == [1.0, 1.5, 2.0]
    assert settings.mt5_position_management.allow_short_entries is False

    monkeypatch.setenv(
        "LTA_MT5_OPPORTUNITY_VALIDATION__AUTOMATIC_APPLY_FILTERS", "true"
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_phase29_rejects_invalid_split_and_cost_order(monkeypatch):
    monkeypatch.setenv(
        "LTA_MT5_OPPORTUNITY_VALIDATION__OUT_OF_SAMPLE_FRACTION", "0.3"
    )
    with pytest.raises(ValidationError):
        AppSettings()

    monkeypatch.delenv(
        "LTA_MT5_OPPORTUNITY_VALIDATION__OUT_OF_SAMPLE_FRACTION"
    )
    monkeypatch.setenv(
        "LTA_MT5_OPPORTUNITY_VALIDATION__COST_STRESS_MULTIPLIERS",
        "[1.0, 2.0, 1.5]",
    )
    with pytest.raises(ValidationError):
        AppSettings()


def test_mt5_professional_watchlist_has_safe_dynamic_candidates(settings):
    expected_forex = {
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
    }
    assert set(settings.professional.watchlist["forex"]) == expected_forex

    configured_symbols = [
        symbol
        for symbols in settings.professional.watchlist.values()
        for symbol in symbols
    ]
    assert len(configured_symbols) == 61
    assert len(set(configured_symbols)) == 61
    assert not any(symbol.endswith(".fs") for symbol in configured_symbols)
    assert settings.mt5_market_universe.maximum_scanned_symbols == 12
    assert settings.mt5_market_universe.category_limits == {
        "forex": 5,
        "mercados_cash": 3,
        "cripto_cfd": 4,
        "metales": 0,
    }


def test_mt5_multi_timeframe_pipeline_is_enabled_and_configurable(settings):
    configured = settings.professional.multi_timeframe
    assert configured.enabled is True
    assert configured.require_for_automatic_buy is True
    assert configured.staged_confirmation_enabled is True
    assert configured.staged_confirmation_valid_bars == 3
    assert configured.staged_comparison_window_bars == 4
    assert configured.zone_lookback == 20
    assert configured.structure_window == 5
    assert set(settings.strategy.maximum_data_age_seconds) >= {
        "5m",
        "15m",
        "1h",
        "4h",
        "1d",
    }
