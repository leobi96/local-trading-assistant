from __future__ import annotations

import streamlit as st


DARK_THEME_CSS = """
<style>
:root {
    --lta-bg: #070b12;
    --lta-panel: #101722;
    --lta-panel-raised: #151e2b;
    --lta-border: #263244;
    --lta-text: #e8edf5;
    --lta-muted: #94a3b8;
    --lta-accent: #38bdf8;
    --lta-success: #22c55e;
    --lta-danger: #ef4444;
}

.stApp {
    background:
        radial-gradient(circle at 78% -10%, rgba(14, 116, 144, 0.14), transparent 32rem),
        linear-gradient(180deg, #080d15 0%, var(--lta-bg) 100%);
    color: var(--lta-text);
}

[data-testid="stHeader"] {
    background: rgba(7, 11, 18, 0.82);
    border-bottom: 1px solid rgba(38, 50, 68, 0.65);
    backdrop-filter: blur(12px);
}

[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0d141f 0%, #090e16 100%);
    border-right: 1px solid var(--lta-border);
}

[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] label {
    color: #cbd5e1;
}

.block-container {
    max-width: 1500px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

h1, h2, h3 {
    color: #f8fafc;
    letter-spacing: -0.025em;
}

h1 {
    background: linear-gradient(90deg, #f8fafc 0%, #7dd3fc 70%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}

[data-testid="stCaptionContainer"] {
    color: var(--lta-muted);
}

[data-testid="stMetric"] {
    min-height: 108px;
    padding: 1rem 1.1rem;
    background: linear-gradient(145deg, rgba(21, 30, 43, 0.96), rgba(13, 20, 31, 0.96));
    border: 1px solid var(--lta-border);
    border-radius: 14px;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.18);
}

[data-testid="stMetricLabel"] {
    color: var(--lta-muted);
}

[data-testid="stMetricValue"] {
    color: #f8fafc;
    font-variant-numeric: tabular-nums;
}

[data-testid="stAlert"] {
    border: 1px solid rgba(71, 85, 105, 0.7);
    border-left-width: 4px;
    border-radius: 12px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
}

[data-testid="stDataFrame"],
[data-testid="stTable"] {
    overflow: hidden;
    border: 1px solid var(--lta-border);
    border-radius: 12px;
}

[data-testid="stExpander"] {
    background: rgba(16, 23, 34, 0.78);
    border: 1px solid var(--lta-border);
    border-radius: 12px;
}

.stButton > button,
.stLinkButton > a {
    min-height: 2.7rem;
    border-radius: 10px;
    border-color: #334155;
    font-weight: 700;
    letter-spacing: 0.01em;
    transition: transform 120ms ease, border-color 120ms ease, box-shadow 120ms ease;
}

.stButton > button:hover,
.stLinkButton > a:hover {
    transform: translateY(-1px);
    border-color: var(--lta-accent);
    box-shadow: 0 8px 24px rgba(14, 165, 233, 0.16);
}

.stButton > button[kind="primary"] {
    border-color: #f87171;
    background: linear-gradient(135deg, #dc2626, #b91c1c);
    box-shadow: 0 8px 24px rgba(220, 38, 38, 0.2);
}

input:focus, textarea:focus, button:focus-visible, a:focus-visible {
    outline: 2px solid var(--lta-accent);
    outline-offset: 2px;
}

[data-testid="stProgressBarTrack"] > div {
    background: linear-gradient(90deg, #0284c7, #22c55e);
}

hr {
    border-color: var(--lta-border);
}
</style>
"""


def apply_dark_theme() -> None:
    """Aplica el acabado visual local sin alterar decisiones de trading."""
    st.markdown(DARK_THEME_CSS, unsafe_allow_html=True)
