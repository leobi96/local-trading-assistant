from pathlib import Path

from local_trading_assistant.ui.theme import DARK_THEME_CSS


def test_dark_theme_is_local_and_preserves_risk_colours():
    assert "--lta-bg: #070b12" in DARK_THEME_CSS
    assert "--lta-danger: #ef4444" in DARK_THEME_CSS
    assert 'button[kind="primary"]' in DARK_THEME_CSS
    assert '[data-testid="stProgressBarTrack"] > div' in DARK_THEME_CSS
    assert "http://" not in DARK_THEME_CSS
    assert "https://" not in DARK_THEME_CSS


def test_streamlit_remains_local_with_dark_base():
    config = Path(".streamlit/config.toml").read_text(encoding="utf-8")
    assert 'address = "127.0.0.1"' in config
    assert 'base = "dark"' in config
