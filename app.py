# ============================================================
# app.py — Trading News Intelligence Dashboard  v4
# ============================================================
# Layout (top → bottom):
#
#   TICKER TAPE         full-width live prices
#   TOP BAR             title + mode badge + source pills + refresh
#   MOOD METER          Heatmap bar + Power Drivers + Stats (no Plotly)
#   TABS                [Macro & Forex | Commodities | Crypto & Indices]
#     └─ asset radio    horizontal selector (free OANDA/TVC/Binance symbols)
#        └─ chart       TradingView Advanced Chart (full tab width)
#        └─ news table  filtered news for selected asset (below chart)
#   MARKET OVERVIEW     full-width tabbed overview widget
#   ECONOMIC CALENDAR   full-width events widget
#   FOOTER
#
# API KEY SECURITY
#   Keys are NEVER hardcoded here.  They are loaded exclusively via
#   config/settings._get_secret(), which checks in this order:
#     1. st.secrets          → Streamlit Community Cloud dashboard
#                              OR local .streamlit/secrets.toml
#     2. os.getenv / .env    → local dev fallback (python-dotenv)
#   See .streamlit/secrets.toml.example for the required key names.
# ============================================================

import logging
import re
from collections import Counter
import streamlit as st
import streamlit.components.v1 as components   # for YouTube iframe embed
from datetime import datetime, timedelta, timezone

# ── MUST be the very first Streamlit call ─────────────────────────────────────
st.set_page_config(
    page_title="Trading Terminal",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

logging.getLogger("yfinance").setLevel(logging.ERROR)
logging.getLogger("urllib3").setLevel(logging.ERROR)

from config.settings import (
    HIGH_IMPACT_ASSETS,
    NEWSAPI_KEY,
    FINNHUB_API_KEY,
    ALPHA_VANTAGE_KEY,
)
from backend.news_fetcher  import NewsFetcher, ConnectionStatus, fetch_cached
from backend.nlp_analyzer  import NLPAnalyzer
from components.tradingview_widget import (
    render_ticker_tape,
    render_advanced_chart,
    render_market_overview,
    render_economic_calendar,
)


# ══════════════════════════════════════════════════════════════════════════════
#  GLOBAL CSS — Professional Dark Terminal Theme
# ══════════════════════════════════════════════════════════════════════════════
st.markdown("""
<style>
/* ── Reset & base ─────────────────────────────────────── */
html, body, [data-testid="stAppViewContainer"], .stApp {
    background-color: #0b0e11 !important;
    color: #d1d4dc !important;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    font-size: 13px;
}
[data-testid="stSidebar"]        { display: none; }
[data-testid="collapsedControl"] { display: none; }
#MainMenu, footer, header        { visibility: hidden; }
.block-container { padding: 0 10px 20px !important; max-width: 100% !important; }

/* ── Top header bar ──────────────────────────────────── */
.top-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px 10px;
    border-bottom: 1px solid #1e2433;
    background: #0b0e11;
}
.top-bar-title {
    font-size: 15px; font-weight: 700; color: #e8eaed; letter-spacing: -0.3px;
}
.live-dot {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 10px; font-weight: 600; color: #26de81;
    text-transform: uppercase; letter-spacing: 0.6px;
}
.live-dot::before {
    content: ''; display: inline-block;
    width: 7px; height: 7px; border-radius: 50%;
    background: #26de81; box-shadow: 0 0 6px #26de81;
    animation: pulse 1.8s infinite;
}
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.35} }
.demo-badge {
    font-size: 10px; padding: 2px 7px; border-radius: 3px;
    background: #1e2a3a; color: #5b8dd9;
    border: 1px solid #2a3f5f; font-weight: 600;
}

/* ── Panel / card ─────────────────────────────────────── */
.panel {
    background: #131722; border: 1px solid #1e2433;
    border-radius: 6px; overflow: hidden;
}
.panel-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 12px;
    background: #0d1117; border-bottom: 1px solid #1e2433;
    font-size: 11px; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.8px; color: #8892a4;
}

/* ── Mood gauge stat cards ────────────────────────────── */
.mood-card {
    padding: 16px 14px;
    border-radius: 6px;
    border: 1px solid #1e2433;
    background: #131722;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 8px;
}
.mood-card-label {
    font-size: 10px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.7px;
}
.mood-card-num {
    font-size: 42px; font-weight: 800; line-height: 1;
    font-family: 'Courier New', monospace;
}
.mood-card-pct { font-size: 12px; color: #8892a4; }
.mood-card-bar-bg {
    width: 100%; height: 4px; background: #1e2433;
    border-radius: 2px; overflow: hidden;
}
.mood-card-bar-fill { height: 4px; border-radius: 2px; }
.mood-card-headline {
    font-size: 11px; color: #8892a4; line-height: 1.45;
    margin-top: 4px; padding-top: 8px; border-top: 1px solid #1e2433;
}
.mood-card-stat-row {
    display: flex; gap: 12px; font-size: 11px; color: #4a5060;
}
.mood-card-stat { display: flex; gap: 4px; align-items: center; }

/* ── Metrics (used in stats row) ─────────────────────── */
[data-testid="metric-container"] {
    background: #131722 !important; border: 1px solid #1e2433;
    border-radius: 5px; padding: 8px 10px !important;
}
[data-testid="stMetricLabel"] { font-size:10px !important; color:#8892a4 !important; }
[data-testid="stMetricValue"] { font-size:18px !important; color:#e8eaed !important; font-weight:700 !important; }

/* ── Streamlit Tabs ───────────────────────────────────── */
[data-testid="stTabs"] > div:first-child {
    background: #0d1117;
    border-bottom: 2px solid #1e2433;
    padding: 0 4px;
    gap: 0;
}
button[data-baseweb="tab"] {
    background: transparent !important;
    border-radius: 0 !important;
    padding: 10px 22px !important;
    font-size: 12px !important;
    font-weight: 700 !important;
    color: #8892a4 !important;
    border-bottom: 2px solid transparent !important;
    transition: all 0.15s !important;
    letter-spacing: 0.3px !important;
    margin-bottom: -2px !important;
}
button[data-baseweb="tab"]:hover {
    color: #e8eaed !important;
    background: rgba(255,255,255,0.03) !important;
}
button[data-baseweb="tab"][aria-selected="true"] {
    color: #58a6ff !important;
    border-bottom: 2px solid #58a6ff !important;
    background: rgba(88,166,255,0.06) !important;
}
[data-testid="stTabContent"] { padding-top: 14px !important; }

/* ── Radio buttons (asset selector inside tabs) ─────── */
div[data-testid="stRadio"] {
    background: transparent;
    padding: 0 0 10px;
}
div[data-testid="stRadio"] > div {
    display: flex; gap: 5px; flex-wrap: wrap;
}
div[data-testid="stRadio"] label {
    padding: 5px 14px !important;
    border: 1px solid #2a2e39 !important;
    border-radius: 4px !important;
    background: #131722 !important;
    color: #8892a4 !important;
    font-size: 11px !important;
    font-weight: 700 !important;
    cursor: pointer !important;
    transition: all 0.15s !important;
    margin: 0 !important;
}
div[data-testid="stRadio"] label:hover {
    background: #1e2433 !important;
    color: #e8eaed !important;
    border-color: #3a4050 !important;
}
/* Hide the actual circle */
div[data-testid="stRadio"] input[type="radio"] { display: none !important; }
div[data-testid="stRadio"] > div > label > div:first-child { display: none !important; }

/* ── News table ───────────────────────────────────────── */
.nt-wrap {
    border: 1px solid #1e2433; border-radius: 6px; overflow: hidden;
    background: #131722;
}
.nt-scroll {
    overflow-x: auto;
    max-height: 400px;
    overflow-y: auto;
    scrollbar-width: thin;
    scrollbar-color: #2a2e39 transparent;
}
.nt-scroll::-webkit-scrollbar { width: 4px; height: 4px; }
.nt-scroll::-webkit-scrollbar-thumb { background: #2a2e39; border-radius: 2px; }
.nt-table {
    width: 100%; border-collapse: collapse; font-size: 12px;
}
.nt-thead th {
    padding: 7px 10px;
    background: #0d1117;
    color: #8892a4;
    font-size: 10px; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.6px;
    border-bottom: 1px solid #1e2433;
    white-space: nowrap;
    position: sticky; top: 0; z-index: 2;
}
.nt-tr { border-bottom: 1px solid #181d2a; }
.nt-tr:hover { background: #161b27; }
.nt-tr:last-child { border-bottom: none; }
.nt-td { padding: 7px 10px; vertical-align: middle; }

/* ── Badges & tags ────────────────────────────────────── */
.tag { display:inline-block; padding:1px 6px; border-radius:3px;
       font-size:10px; font-weight:700; letter-spacing:0.4px; }
.tag-critical { background:#ff3b3b18; color:#ff3b3b; border:1px solid #ff3b3b44; }
.tag-high     { background:#ff8c0018; color:#ff8c00; border:1px solid #ff8c0044; }
.tag-medium   { background:#ffa50018; color:#ffa500; border:1px solid #ffa50044; }
.tag-low      { background:#26de8118; color:#26de81; border:1px solid #26de8144; }

.sent-dot {
    display:inline-flex; align-items:center; justify-content:center;
    width:32px; height:17px; border-radius:3px;
    font-size:9px; font-weight:700; letter-spacing:0.3px; flex-shrink:0;
}
.sent-bull { background:#26de8120; color:#26de81; border:1px solid #26de8140; }
.sent-bear { background:#ff3b3b20; color:#ff5555; border:1px solid #ff3b3b40; }
.sent-neut { background:#8892a420; color:#8892a4; border:1px solid #8892a440; }

.source-tag {
    display:inline-block; padding:1px 5px; border-radius:3px;
    font-size:9px; font-weight:700;
    background:#1e2a3a; color:#5b8dd9; border:1px solid #2a3f5f;
    letter-spacing:0.4px; text-transform:uppercase;
}
.chip {
    display:inline-block; padding:1px 6px; border-radius:10px;
    font-size:10px; font-weight:700; margin:1px;
}
.score-circle {
    display:inline-flex; align-items:center; justify-content:center;
    width:26px; height:26px; border-radius:50%;
    font-size:10px; font-weight:800; flex-shrink:0;
}
.time-lbl { font-size:10px; color:#4a5060; white-space:nowrap; }

/* ── Expander ─────────────────────────────────────────── */
[data-testid="stExpander"] details {
    background: #0d1117 !important; border: 1px solid #1e2433 !important;
    border-radius: 5px !important;
}
[data-testid="stExpander"] summary { font-size:11px !important; color:#5b8dd9 !important; }

/* ── Live TV section ─────────────────────────────────── */
/* Glassmorphism info panel (header row) */
.tv-glass-panel {
    background: rgba(13, 17, 23, 0.85);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid rgba(88, 166, 255, 0.14);
    border-radius: 10px;
    padding: 12px 16px;
    box-shadow: 0 4px 22px rgba(0, 0, 0, 0.45),
                inset 0 1px 0 rgba(255,255,255,0.04);
    margin-bottom: 10px;
    display: flex; align-items: center; justify-content: space-between;
    flex-wrap: wrap; gap: 8px;
}
/* ON AIR pulsing badge */
.tv-on-air {
    display: inline-flex; align-items: center; gap: 6px;
    font-size: 10px; font-weight: 900; color: #ef4444;
    text-transform: uppercase; letter-spacing: 1px;
}
.tv-on-air::before {
    content: '';
    display: inline-block;
    width: 7px; height: 7px; border-radius: 50%;
    background: #ef4444;
    box-shadow: 0 0 8px #ef444460;
    animation: pulse 1.2s infinite;
}
/* Session clock row */
.session-row {
    display: flex; gap: 6px; flex-wrap: wrap;
}
.session-pill {
    padding: 3px 9px; border-radius: 10px; font-size: 10px; font-weight: 700;
    border: 1px solid #2a2e39; color: #4a5060; background: transparent;
    white-space: nowrap;
}
.session-pill.open {
    background: #26de8120; color: #26de81; border-color: #26de8140;
    box-shadow: 0 0 8px #26de8120;
}
/* Remote control label above selectbox */
.tv-remote-label {
    font-size: 10px !important; font-weight: 700 !important;
    color: #4a5060 !important;
    text-transform: uppercase; letter-spacing: 0.7px;
    margin: 0 0 2px !important; padding: 0 !important;
    line-height: 1.4 !important;
}

/* ── JUST IN tag (< 1 h old articles) ───────────────── */
.just-in-tag {
    display: inline-block;
    padding: 1px 5px;
    border-radius: 3px;
    font-size: 9px;
    font-weight: 900;
    letter-spacing: 0.5px;
    text-transform: uppercase;
    background: #ef444420;
    color: #ef4444;
    border: 1px solid #ef444450;
    margin-right: 5px;
    vertical-align: middle;
    animation: pulse 1.6s infinite;
}

/* ── Misc ─────────────────────────────────────────────── */
.sec-sep { height:1px; background:#1e2433; margin:10px 0; }
iframe { display: block; }
div[data-testid="column"] .stButton > button {
    width:100%; padding:4px 8px; font-size:11px; font-weight:700;
    border-radius:4px; background:#131722; color:#8892a4;
    border:1px solid #2a2e39; transition:all 0.15s;
}
div[data-testid="column"] .stButton > button:hover {
    background:#1e2433; color:#e8eaed; border-color:#3a4050;
}
div[data-testid="column"] .stButton > button[kind="primary"] {
    background:#1a2640 !important; color:#58a6ff !important;
    border-color:#58a6ff !important;
}
</style>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  TAB / ASSET CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Three tabs — each maps asset names to free TradingView symbols (OANDA/TVC/Binance)
TAB_CONFIG = [
    {
        "label":   "📈 Macro & Forex",
        "assets":  ["EUR/USD", "GBP/USD", "USD/JPY"],
        "ss_key":  "tab_macro",
        "default": "EUR/USD",
        "desc":    "Fed · ECB · BoE · BoJ rate divergence plays",
    },
    {
        "label":   "🛢️ Commodities",
        "assets":  ["XAU/USD", "OIL/WTI"],
        "ss_key":  "tab_commodity",
        "default": "XAU/USD",
        "desc":    "OPEC · Safe-haven · Inflation hedges",
    },
    {
        "label":   "₿ Crypto & Indices",
        "assets":  ["BTC/USD", "US30", "NAS100"],
        "ss_key":  "tab_crypto",
        "default": "BTC/USD",
        "desc":    "Risk-on · ETF flows · Tech sentiment",
    },
]

# Keyword bank — used to augment NLP asset-matching in news filtering.
# When an article is not tagged by the NLP pipeline for an asset, we
# fall back to searching these keywords in the title + description.
ASSET_KEYWORDS: dict = {
    "EUR/USD": ["eur", "euro", "ecb", "eurozone", "lagarde", "european central",
                "eu gdp", "eu inflation", "euro area"],
    "GBP/USD": ["gbp", "pound", "sterling", "boe", "bank of england",
                "uk inflation", "uk gdp", "britain", "british"],
    "USD/JPY": ["jpy", "yen", "boj", "bank of japan", "japan", "japanese",
                "usdjpy", "usd/jpy"],
    "XAU/USD": ["gold", "xau", "bullion", "precious metal", "safe haven",
                "xauusd", "xau/usd"],
    "OIL/WTI": ["oil", "crude", "wti", "opec", "barrel", "bpd", "petroleum",
                "energy supply", "oil price"],
    "BTC/USD": ["bitcoin", "btc", "crypto", "blockchain", "defi", "satoshi",
                "cryptocurrency", "digital asset"],
    "ETH/USD": ["ethereum", "eth", "defi", "smart contract", "ether"],
    "US30":    ["dow jones", "dow", "us30", "djia", "dow industrial",
                "wall street", "blue chip"],
    "NAS100":  ["nasdaq", "nas100", "tech stock", "technology sector",
                "apple", "microsoft", "nvidia", "semiconductor"],
    "SPX500":  ["s&p", "spx", "s&p 500", "equity market", "stock market",
                "broad market"],
}

# Asset display metadata (color + emoji for chips not in HIGH_IMPACT_ASSETS)
EXTRA_ASSET_META: dict = {
    "USD/JPY": {"color": "#FF9800", "emoji": "💴"},
    "NAS100":  {"color": "#9C27B0", "emoji": "📡"},
}

# ── Live TV Channels ──────────────────────────────────────────────────────────
# Format: "Channel Name" → direct watch?v= URL (or non-YouTube URL for CNN)
# _build_embed_url() extracts the video ID for YouTube links and constructs
# a proper embed URL; non-YouTube URLs are passed to the iframe src as-is.
LIVE_TV_CHANNELS: dict = {
    "Bloomberg Business":          "https://www.youtube.com/watch?v=iEpJwprxDdk",
    "Sky News":                    "https://www.youtube.com/watch?v=YDvsBbKfLPA",
    "Yahoo Finance":               "https://www.youtube.com/watch?v=KQp-e_XQnDE",
    "Reuters":                     "https://www.youtube.com/watch?v=78J8lfsUpQM",
    "DW News":                     "https://www.youtube.com/watch?v=LuKwFajn37U",
    "France 24 English":           "https://www.youtube.com/watch?v=l8PMl7tUDIE",
    "Al Jazeera English":          "https://www.youtube.com/watch?v=gCNeDWCI0vo",
    "NBC News NOW":                "https://www.youtube.com/watch?v=e5zV5E__YFc",
    "CNN Business":                "https://edition.cnn.com/videos/fast/cnni-fast",
    "CNA - Channel News Asia":     "https://www.youtube.com/watch?v=XWq5kBlakcQ",
    "ABC News Australia (Sydney)": "https://www.youtube.com/watch?v=vOTiJkg1voo",
    "ABC News USA":                "https://www.youtube.com/watch?v=iipR5yUp36o",
}


def _build_embed_url(url: str) -> str:
    """Convert a YouTube watch?v= URL to a proper embed URL; return other URLs as-is."""
    if "youtube.com/watch?v=" in url:
        video_id = url.split("watch?v=")[1].split("&")[0]
        return f"https://www.youtube.com/embed/{video_id}?autoplay=1&mute=1"
    return url  # CNN or any non-YouTube URL — use as-is

# ── Trading session schedule (UTC) for the session clock ─────────────────────
SESSION_SCHEDULE = [
    ("🦘 Sydney",  0,  7),
    ("🗼 Tokyo",   0,  9),
    ("🏦 London",  8, 17),
    ("🗽 New York",13, 22),
]


# ══════════════════════════════════════════════════════════════════════════════
#  SESSION STATE
# ══════════════════════════════════════════════════════════════════════════════
for _tab in TAB_CONFIG:
    if _tab["ss_key"] not in st.session_state:
        st.session_state[_tab["ss_key"]] = _tab["default"]

# Live TV channel selection
if "tv_channel" not in st.session_state:
    st.session_state.tv_channel = list(LIVE_TV_CHANNELS.keys())[0]


# ══════════════════════════════════════════════════════════════════════════════
#  CACHED RESOURCES
# ══════════════════════════════════════════════════════════════════════════════
@st.cache_resource
def _analyzer() -> NLPAnalyzer:
    return NLPAnalyzer()


@st.cache_resource
def _fetcher() -> NewsFetcher:
    return NewsFetcher(
        finnhub_key       = FINNHUB_API_KEY,
        alpha_vantage_key = ALPHA_VANTAGE_KEY,
        newsapi_key       = NEWSAPI_KEY,
    )


@st.cache_data(ttl=300, show_spinner=False)
def load_news() -> tuple:
    """
    Fetch + NLP-score all articles.  Cached 5 minutes (free-tier safe).
    Returns (processed_list, mode_string).
    mode_string = "live" | "partial" | "stale" | "no_data"

    Caching layers (rate-limit protection):
    ─────────────────────────────────────────
    • fetch_cached() in news_fetcher.py  → raw API fetch, @st.cache_data(ttl=300)
    • @st.cache_data(ttl=300) here       → NLP result also cached for 5 min
    → 100 concurrent users trigger at most 1 real API call per 5-min window.

    Graceful fallback:
    ──────────────────
    • fetch_cached() never raises — it returns stale data or ([], "no_data").
    • The outer try/except here catches any unexpected failure so the Streamlit
      app never shows an unhandled exception to end users.
    """
    try:
        articles, mode = fetch_cached(FINNHUB_API_KEY, ALPHA_VANTAGE_KEY, NEWSAPI_KEY)
    except Exception as exc:
        print(f"[load_news] Unexpected error from fetch_cached: "
              f"{type(exc).__name__}: {exc}")
        return [], "no_data"
    out = []
    for a in articles:
        s = _analyzer().analyze(a.full_text, a.title)
        out.append({
            "title":       a.title,
            "desc":        a.description,
            "url":         a.url,
            "source":      a.source,
            "pub":         a.published_at,
            "category":    a.category,
            "av_sentiment": a.av_sentiment,
            "level":       s.level,
            "score":       s.score,
            "sentiment":   s.sentiment,
            "compound":    s.vader_compound,
            "assets":      s.affected_assets,
            "explanation": s.explanation,
            "keywords":    s.keywords,
            "badge_color": s.badge_color,
            "sent_emoji":  s.sentiment_emoji,
            "lvl_emoji":   s.level_emoji,
        })
    # Sort newest-first (primary). Score is preserved per-item for badges/gauges.
    def _pub_dt(x):
        try:
            dt = datetime.fromisoformat(x["pub"].replace("Z", "+00:00"))
            # Normalize to UTC-aware to avoid TypeError when sorting mixed
            # naive (Finnhub/AV) and aware (NewsAPI) datetimes together.
            return dt.astimezone(timezone.utc)
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=_pub_dt, reverse=True)
    return out, mode


# ══════════════════════════════════════════════════════════════════════════════
#  HELPER FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════

def time_ago(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        m  = int((datetime.now(dt.tzinfo) - dt).total_seconds() / 60)
        if m < 1:    return "now"
        if m < 60:   return f"{m}m"
        if m < 1440: return f"{m // 60}h"
        return f"{m // 1440}d"
    except:
        return ""


def sent_html(s: str) -> str:
    if s == "BULLISH": return '<span class="sent-dot sent-bull">BULL</span>'
    if s == "BEARISH": return '<span class="sent-dot sent-bear">BEAR</span>'
    return '<span class="sent-dot sent-neut">NEUT</span>'


def tag_html(level: str) -> str:
    icons  = {"CRITICAL": "⚡", "HIGH": "🔥", "MEDIUM": "⚠️", "LOW": "ℹ️"}
    styles = {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "LOW": "low"}
    return (f'<span class="tag tag-{styles.get(level, "low")}">'
            f'{icons.get(level, "")} {level}</span>')


def chip_html(a) -> str:
    return (f'<span class="chip" style="background:{a.color}18;'
            f'color:{a.color};border:1px solid {a.color}44;">'
            f'{a.emoji} {a.name}</span>')


def score_badge(score: float, level: str) -> str:
    pct = int(score * 100)
    colors = {"CRITICAL": "#ff3b3b", "HIGH": "#ff8c00", "MEDIUM": "#ffa500", "LOW": "#26de81"}
    c = colors.get(level, "#8892a4")
    return (f'<span class="score-circle" style="background:{c}18;'
            f'color:{c};border:1px solid {c}44;">{pct}</span>')


def filter_news_for_asset(news: list, asset_name: str) -> list:
    """
    Two-pass filter:
      Pass 1 — NLP pipeline assigned this asset to the article (precise).
      Pass 2 — Keyword search on title + description (catches assets not in
                HIGH_IMPACT_ASSETS like USD/JPY and NAS100).
    Combined and deduped, capped at 25 articles.
    """
    # Pass 1: NLP asset tags
    by_nlp   = [n for n in news
                if any(getattr(a, "name", "") == asset_name for a in n.get("assets", []))]
    seen_urls = {n["url"] for n in by_nlp}

    # Pass 2: keyword augment
    keywords = ASSET_KEYWORDS.get(asset_name, [])
    if keywords:
        for n in news:
            if n["url"] in seen_urls:
                continue
            text = (n["title"] + " " + n["desc"]).lower()
            if any(kw.lower() in text for kw in keywords):
                by_nlp.append(n)
                seen_urls.add(n["url"])

    return by_nlp[:25]


# ══════════════════════════════════════════════════════════════════════════════
#  MARKET MOOD METER  (pure-HTML, no Plotly)
# ══════════════════════════════════════════════════════════════════════════════

_MOOD_STOP = {
    "the","a","an","in","of","to","for","and","or","but","is","are","was","were",
    "it","its","this","that","on","at","by","be","as","with","from","has","have",
    "had","not","will","can","may","would","said","says","new","after","over",
    "more","also","up","us","than","he","she","they","we","all","into","about",
    "could","been","time","now","if","when","their","his","her","our","what",
    "which","who","how","where","why","just","out","use","used","year","years",
    "week","weeks","first","last","market","markets","stock","stocks","amid",
    "price","prices","data","report","reports","news",
}


def build_mood_meter(news_items: list) -> dict:
    """
    Pure-data mood meter — no Plotly dependency.

    Filters strictly to the last 12 hours, computes compound average,
    assigns professional zone labels, calculates 1h momentum,
    and extracts top-5 power words.

    Returns a dict consumed by the render block below.
    """
    now        = datetime.now(timezone.utc)
    cutoff_12h = now - timedelta(hours=12)
    cutoff_1h  = now - timedelta(hours=1)
    cutoff_2h  = now - timedelta(hours=2)

    def _safe_dt(iso: str):
        try:
            return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            return now  # treat unparseable as "now" so it passes 12h gate

    # ── Strict 12-hour filter ──────────────────────────────────────────────────
    fresh = [n for n in news_items if _safe_dt(n["pub"]) >= cutoff_12h]

    # ── Core stats ────────────────────────────────────────────────────────────
    total  = len(fresh)
    bull_n = sum(1 for n in fresh if n.get("sentiment") == "BULLISH")
    bear_n = sum(1 for n in fresh if n.get("sentiment") == "BEARISH")
    neut_n = total - bull_n - bear_n
    crit_n = sum(1 for n in fresh if n.get("level") == "CRITICAL")

    compounds = [n["compound"] for n in fresh if "compound" in n]
    avg = round(sum(compounds) / len(compounds), 4) if compounds else 0.0

    # ── Professional zone labels ───────────────────────────────────────────────
    if avg >= 0.50:
        zone_label = "⚡ Liquidity Hunt Zone — Extreme Greed"
        zone_color = "#00c853"
        zone_bg    = "rgba(0,200,83,0.12)"
    elif avg >= 0.15:
        zone_label = "🟢 Momentum Expansion — Risk-On"
        zone_color = "#26de81"
        zone_bg    = "rgba(38,222,129,0.10)"
    elif avg <= -0.50:
        zone_label = "⚡ Liquidity Hunt Zone — Extreme Fear"
        zone_color = "#e53935"
        zone_bg    = "rgba(229,57,53,0.12)"
    elif avg <= -0.15:
        zone_label = "🔴 Structural Correction — Risk-Off"
        zone_color = "#ff5555"
        zone_bg    = "rgba(255,85,85,0.10)"
    else:
        zone_label = "⬜ Structural Consolidation — Neutral"
        zone_color = "#8892a4"
        zone_bg    = "rgba(136,146,164,0.10)"

    # ── Momentum: last 1h vs previous 1h ─────────────────────────────────────
    last_1h  = [n["compound"] for n in fresh
                if _safe_dt(n["pub"]) >= cutoff_1h and "compound" in n]
    prev_1h  = [n["compound"] for n in fresh
                if cutoff_2h <= _safe_dt(n["pub"]) < cutoff_1h and "compound" in n]
    avg_1h   = sum(last_1h) / len(last_1h)   if last_1h  else 0.0
    avg_prev = sum(prev_1h) / len(prev_1h)   if prev_1h  else 0.0
    delta    = avg_1h - avg_prev

    if abs(delta) < 0.02:
        momentum_icon  = "➡"
        momentum_label = "Flat (no change)"
        momentum_color = "#8892a4"
    elif delta > 0:
        momentum_icon  = "↑"
        momentum_label = f"+{delta:.3f} Rising"
        momentum_color = "#26de81"
    else:
        momentum_icon  = "↓"
        momentum_label = f"{delta:.3f} Falling"
        momentum_color = "#ff5555"

    # ── Top-5 power words ─────────────────────────────────────────────────────
    word_counts: Counter = Counter()
    for n in fresh:
        text  = (n.get("title", "") + " " + n.get("desc", "")).lower()
        words = re.findall(r'\b[a-z]{4,}\b', text)
        for w in words:
            if w not in _MOOD_STOP:
                word_counts[w] += 1
    top_words = [w for w, _ in word_counts.most_common(15)
                 if w not in _MOOD_STOP][:5]

    # ── Needle position: avg ∈ [-1, 1] → [0%, 100%] ──────────────────────────
    needle_pct = int((avg + 1) / 2 * 100)
    needle_pct = max(2, min(98, needle_pct))

    return {
        "avg":            avg,
        "total":          total,
        "bull_n":         bull_n,
        "bear_n":         bear_n,
        "neut_n":         neut_n,
        "crit_n":         crit_n,
        "zone_label":     zone_label,
        "zone_color":     zone_color,
        "zone_bg":        zone_bg,
        "momentum_icon":  momentum_icon,
        "momentum_label": momentum_label,
        "momentum_color": momentum_color,
        "top_words":      top_words,
        "needle_pct":     needle_pct,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  NEWS TABLE  (rendered as HTML inside each tab)
# ══════════════════════════════════════════════════════════════════════════════

def render_news_table(news_items: list, asset_name: str = "", max_rows: int = 20) -> str:
    """
    Compact HTML table — Score | Headline | Sentiment | Impact | Source | Time.
    Embedded inside st.markdown(unsafe_allow_html=True) below each tab chart.
    """
    if not news_items:
        return (
            '<div style="padding:28px; text-align:center; color:#4a5060; '
            'font-size:13px; background:#131722; border-radius:6px; '
            'border:1px solid #1e2433;">'
            f'No relevant news found for <b style="color:#8892a4">{asset_name}</b>.'
            '</div>'
        )

    rows = ""
    for item in news_items[:max_rows]:
        t   = time_ago(item["pub"])
        pct = int(item["score"] * 100)
        c   = item["badge_color"]
        lvl = item["level"]
        url = item.get("url", "#")
        src = item["source"][:18]
        headline = (item["title"][:95] + "…") if len(item["title"]) > 95 else item["title"]

        # ── JUST IN tag — shown when article is < 60 minutes old ─────────────
        try:
            pub_dt   = datetime.fromisoformat(item["pub"].replace("Z", "+00:00"))
            mins_old = int((datetime.now(pub_dt.tzinfo) - pub_dt).total_seconds() / 60)
            just_in  = mins_old < 60
        except Exception:
            just_in = False
        just_in_html = '<span class="just-in-tag">🔴 JUST IN</span>' if just_in else ""

        # Sentiment badge colours
        sent = item["sentiment"]
        sc   = {"BULLISH": "#26de81", "BEARISH": "#ff5555"}.get(sent, "#8892a4")
        sbg  = {"BULLISH": "#26de8120", "BEARISH": "#ff555520"}.get(sent, "#8892a420")
        slbl = {"BULLISH": "▲ BULL", "BEARISH": "▼ BEAR"}.get(sent, "◆ NEUT")

        # Impact badge colours
        lc  = {"CRITICAL": "#ff3b3b", "HIGH": "#ff8c00",
                "MEDIUM": "#ffa500", "LOW": "#26de81"}.get(lvl, "#8892a4")
        lbg = {"CRITICAL": "#ff3b3b18", "HIGH": "#ff8c0018",
                "MEDIUM": "#ffa50018", "LOW": "#26de8118"}.get(lvl, "#8892a418")
        lic = {"CRITICAL": "⚡", "HIGH": "🔥", "MEDIUM": "⚠", "LOW": "ℹ"}.get(lvl, "•")

        # Bold headline for JUST IN items
        headline_style = "font-weight:700;color:#e8eaed;" if just_in else "font-weight:500;color:#ccd3e0;"

        rows += f"""
        <tr class="nt-tr"
            onmouseover="this.style.background='#161b27'"
            onmouseout="this.style.background='transparent'">
          <td class="nt-td" style="white-space:nowrap;">
            <span style="display:inline-flex;align-items:center;justify-content:center;
                  width:26px;height:26px;border-radius:50%;
                  background:{c}18;color:{c};border:1px solid {c}44;
                  font-size:10px;font-weight:800;">{pct}</span>
          </td>
          <td class="nt-td">
            {just_in_html}<a href="{url}" target="_blank"
               style="{headline_style}text-decoration:none;font-size:12px;
                      line-height:1.45;">{headline}</a>
          </td>
          <td class="nt-td" style="text-align:center;white-space:nowrap;">
            <span style="display:inline-block;padding:2px 7px;border-radius:3px;
                  font-size:10px;font-weight:700;background:{sbg};color:{sc};">{slbl}</span>
          </td>
          <td class="nt-td" style="text-align:center;white-space:nowrap;">
            <span style="display:inline-block;padding:2px 6px;border-radius:3px;
                  font-size:10px;font-weight:700;background:{lbg};color:{lc};">{lic} {lvl}</span>
          </td>
          <td class="nt-td" style="white-space:nowrap;">
            <span class="source-tag">{src}</span>
          </td>
          <td class="nt-td" style="text-align:right;white-space:nowrap;">
            <span class="time-lbl">{t}</span>
          </td>
        </tr>"""

    return f"""
    <div class="nt-wrap">
      <div class="nt-scroll">
        <table class="nt-table">
          <thead class="nt-thead">
            <tr>
              <th style="text-align:left;width:34px;">Score</th>
              <th style="text-align:left;">Headline</th>
              <th style="text-align:center;width:80px;">Sentiment</th>
              <th style="text-align:center;width:100px;">Impact</th>
              <th style="text-align:left;width:120px;">Source</th>
              <th style="text-align:right;width:50px;">Time</th>
            </tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </div>"""


# ══════════════════════════════════════════════════════════════════════════════
#  SOURCE PILL HELPER
# ══════════════════════════════════════════════════════════════════════════════

def _src_pill(name: str, ok: bool, count: int = 0, err: str = "") -> str:
    if ok:
        return (
            f'<span style="font-size:10px;padding:2px 7px;border-radius:3px;'
            f'background:#26de8120;color:#26de81;border:1px solid #26de8140;'
            f'font-weight:600;">🟢 {name} ({count})</span>'
        )
    if err:
        short_err = err[:30]
        return (
            f'<span style="font-size:10px;padding:2px 7px;border-radius:3px;'
            f'background:#ff3b3b20;color:#ff5555;border:1px solid #ff3b3b40;'
            f'font-weight:600;" title="{short_err}">🔴 {name}</span>'
        )
    return (
        f'<span style="font-size:10px;padding:2px 7px;border-radius:3px;'
        f'background:#1e2433;color:#4a5060;border:1px solid #2a2e39;'
        f'font-weight:600;">⚪ {name}</span>'
    )


# ══════════════════════════════════════════════════════════════════════════════
#  ── RENDER START ──────────────────────────────────────────────────────────
# ══════════════════════════════════════════════════════════════════════════════

# ─── 1. TICKER TAPE ──────────────────────────────────────────────────────────
render_ticker_tape()


# ─── 2. CONNECTION TEST (once per session) ───────────────────────────────────
if "conn_status" not in st.session_state:
    with st.spinner("Testing API connections…"):
        st.session_state.conn_status = _fetcher().test_connection()

cs: ConnectionStatus = st.session_state.conn_status

# Build mode badge
if cs.mode == "live":
    mode_badge = '<span class="live-dot">Live</span>'
elif cs.mode == "partial":
    mode_badge = '<span class="live-dot" style="color:#ffa500;">Partial Live</span>'
elif cs.mode == "no_data":
    mode_badge = (
        '<span class="demo-badge" style="background:#ff3b3b20;'
        'color:#ff5555;border-color:#ff3b3b44;">⚠ API ERROR</span>'
    )
else:
    mode_badge = '<span class="demo-badge">DEMO MODE</span>'

fh_pill = _src_pill("Finnhub",       cs.finnhub,
                     cs.article_counts.get("finnhub", 0),
                     cs.errors.get("finnhub", ""))
av_pill = _src_pill("Alpha Vantage", cs.alpha_vantage,
                     cs.article_counts.get("alpha_vantage", 0),
                     cs.errors.get("alpha_vantage", ""))
na_pill = _src_pill("NewsAPI",       bool(NEWSAPI_KEY), 0, "")


# ─── 3. TOP BAR ──────────────────────────────────────────────────────────────
hdr_l, hdr_r = st.columns([1, 1], gap="small")

with hdr_l:
    st.markdown(f"""
    <div class="top-bar" style="border-bottom:none; padding-bottom:6px;">
      <span class="top-bar-title">📊 Trading News Terminal</span>
      {mode_badge}
      <span style="color:#4a5060;font-size:11px;">
        {datetime.now().strftime("%H:%M:%S")}
      </span>
    </div>
    """, unsafe_allow_html=True)

with hdr_r:
    btn_c1, btn_c2 = st.columns([5, 1])
    with btn_c1:
        st.markdown(f"""
        <div style="display:flex;gap:5px;align-items:center;
                    padding:10px 0 6px;justify-content:flex-end;">
          {fh_pill} {av_pill} {na_pill}
        </div>""", unsafe_allow_html=True)
    with btn_c2:
        if st.button("🔄", help="Clear cache and refresh news", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

st.markdown("<div style='height:4px'></div>", unsafe_allow_html=True)


# ─── 4. LOAD NEWS ────────────────────────────────────────────────────────────
with st.spinner(""):
    news, data_mode = load_news()


# ─── 5. DATA MODE BANNER ─────────────────────────────────────────────────────
_mc = {"live": "#26de81", "partial": "#ffa500", "stale": "#e6b800", "no_data": "#ff3b3b"}.get(data_mode, "#8892a4")
_mb = {"live": "#26de8120", "partial": "#ffa50020", "stale": "#e6b80020", "no_data": "#ff3b3b20"}.get(data_mode, "#8892a420")
_mr = {"live": "#26de8140", "partial": "#ffa50040", "stale": "#e6b80040", "no_data": "#ff3b3b40"}.get(data_mode, "#8892a440")
_ml = {
    "live":    "🟢 LIVE DATA",
    "partial": "🟡 PARTIAL LIVE",
    "stale":   "🟡 CACHED DATA — API temporarily unavailable, showing last good fetch",
    "no_data": "🔴 API ERROR — verify secrets in Streamlit Cloud dashboard",
}.get(data_mode, "❓ UNKNOWN")

_src_parts = []
if cs.finnhub:       _src_parts.append("Finnhub")
if cs.alpha_vantage: _src_parts.append("Alpha Vantage")
_cache_note = " (cached)" if data_mode == "stale" else ""
_src_txt = (" + ".join(_src_parts) + f" · {len(news)} articles · VADER NLP{_cache_note}"
            if _src_parts else "0 articles — verify secrets in Streamlit Cloud dashboard")

st.markdown(f"""
<div style="padding:5px 12px;border-radius:5px;margin-bottom:8px;
            background:{_mb};border:1px solid {_mr};
            display:flex;align-items:center;justify-content:space-between;">
  <span style="color:{_mc};font-weight:700;font-size:11px;">{_ml}</span>
  <span style="color:{_mc};font-size:10px;opacity:0.8;">{_src_txt}</span>
</div>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  6. MARKET MOOD METER  —  Full-width heatmap bar + power drivers + stats
# ══════════════════════════════════════════════════════════════════════════════
_mm = build_mood_meter(news)

# ── Build power-driver pills HTML ─────────────────────────────────────────────
_pill_colors = ["#58a6ff", "#f78166", "#d2a8ff", "#79c0ff", "#56d364"]
_power_pills = "".join(
    f'<span style="background:{_pill_colors[i % len(_pill_colors)]}18;'
    f'color:{_pill_colors[i % len(_pill_colors)]};'
    f'border:1px solid {_pill_colors[i % len(_pill_colors)]}44;'
    f'border-radius:20px;padding:3px 11px;font-size:11px;font-weight:700;'
    f'letter-spacing:0.3px;">{w.upper()}</span>'
    for i, w in enumerate(_mm["top_words"])
) if _mm["top_words"] else '<span style="color:#4a5060;font-size:11px;">Insufficient data</span>'

# ── Build stat mini-cards HTML ────────────────────────────────────────────────
_total      = _mm["total"] or 1   # guard /0
_bear_pct   = int(_mm["bear_n"] / _total * 100)
_bull_pct   = int(_mm["bull_n"] / _total * 100)
_neut_pct   = int(_mm["neut_n"] / _total * 100)
_crit_pct   = int(_mm["crit_n"] / _total * 100)

def _stat_card(label, value, pct, color, bar_color):
    return (
        f'<div style="background:#0d1117;border:1px solid #1e2433;border-radius:7px;'
        f'padding:12px 14px;">'
        f'<div style="font-size:9px;font-weight:800;text-transform:uppercase;'
        f'letter-spacing:0.8px;color:{color};margin-bottom:6px;">{label}</div>'
        f'<div style="font-size:28px;font-weight:800;color:{color};'
        f'font-family:\'Courier New\',monospace;line-height:1;">{value}</div>'
        f'<div style="font-size:10px;color:#4a5060;margin:4px 0 6px;">{pct}% of {_mm["total"]}</div>'
        f'<div style="height:3px;background:#1e2433;border-radius:2px;overflow:hidden;">'
        f'<div style="height:3px;width:{pct}%;background:{bar_color};'
        f'border-radius:2px;"></div></div>'
        f'</div>'
    )

_stat_cards = (
    _stat_card("🔴 Bearish",  _mm["bear_n"], _bear_pct, "#ff5555", "#ff3b3b")
    + _stat_card("⬜ Neutral",  _mm["neut_n"], _neut_pct, "#8892a4", "#6e7681")
    + _stat_card("🟢 Bullish",  _mm["bull_n"], _bull_pct, "#26de81", "#1fba6d")
    + _stat_card("⚡ Critical", _mm["crit_n"], _crit_pct, "#ff8c00", "#e07800")
)

# ── Render ────────────────────────────────────────────────────────────────────
st.markdown(f"""
<div style="background:#131722;border:1px solid #1e2433;border-radius:8px;
            padding:18px 22px;margin-bottom:14px;">

  <!-- ── Row 1: title + momentum ──────────────────────────────────── -->
  <div style="display:flex;align-items:center;justify-content:space-between;
              margin-bottom:14px;">
    <div style="font-size:11px;font-weight:700;text-transform:uppercase;
                letter-spacing:0.8px;color:#8892a4;">
      🧭 Market Mood Meter &nbsp;·&nbsp; 12h VADER Sentiment Analysis
      &nbsp;<span style="font-weight:400;color:#4a5060;">({_mm["total"]} articles)</span>
    </div>
    <div style="display:flex;align-items:center;gap:8px;">
      <span style="font-size:10px;color:#4a5060;text-transform:uppercase;
                   letter-spacing:0.6px;">1h Momentum</span>
      <span style="font-size:14px;font-weight:800;color:{_mm["momentum_color"]};">
        {_mm["momentum_icon"]} {_mm["momentum_label"]}
      </span>
    </div>
  </div>

  <!-- ── Row 2: score + zone label ────────────────────────────────── -->
  <div style="display:flex;align-items:center;gap:14px;margin-bottom:18px;">
    <span style="font-size:32px;font-weight:900;color:{_mm["zone_color"]};
                 font-family:'Courier New',monospace;line-height:1;">
      {_mm["avg"]:+.3f}
    </span>
    <span style="background:{_mm["zone_bg"]};
                 border:1px solid {_mm["zone_color"]}44;
                 border-radius:20px;padding:5px 16px;
                 font-size:13px;font-weight:700;color:{_mm["zone_color"]};">
      {_mm["zone_label"]}
    </span>
  </div>

  <!-- ── Row 3: heatmap bar with needle ───────────────────────────── -->
  <div style="position:relative;margin-bottom:22px;">
    <!-- gradient bar -->
    <div style="height:18px;border-radius:9px;
                background:linear-gradient(to right,
                  #b71c1c 0%, #e53935 15%, #ff5555 28%,
                  #ff8c00 38%, #8892a4 48%, #8892a4 52%,
                  #26de81 62%, #00c853 80%, #00a846 100%);
                border:1px solid #2a2e39;"></div>
    <!-- needle -->
    <div style="position:absolute;top:-5px;left:{_mm["needle_pct"]}%;
                transform:translateX(-50%);
                width:4px;height:28px;
                background:#ffffff;border-radius:2px;
                box-shadow:0 0 10px rgba(255,255,255,0.75);"></div>
    <!-- needle label -->
    <div style="position:absolute;top:26px;left:{_mm["needle_pct"]}%;
                transform:translateX(-50%);
                font-size:9px;font-weight:700;color:{_mm["zone_color"]};
                white-space:nowrap;">
      {_mm["avg"]:+.3f}
    </div>
    <!-- axis labels -->
    <div style="display:flex;justify-content:space-between;
                margin-top:22px;
                font-size:8px;color:#4a5060;font-weight:700;
                text-transform:uppercase;letter-spacing:0.5px;">
      <span>Extreme Fear</span>
      <span>Risk-Off</span>
      <span>Neutral</span>
      <span>Risk-On</span>
      <span>Extreme Greed</span>
    </div>
  </div>

  <!-- ── Row 4: power drivers ─────────────────────────────────────── -->
  <div style="margin-bottom:16px;">
    <div style="font-size:9px;font-weight:800;color:#4a5060;
                text-transform:uppercase;letter-spacing:0.8px;margin-bottom:8px;">
      ⚡ Power Drivers — Top Keywords Driving Sentiment
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      {_power_pills}
    </div>
  </div>

  <!-- ── Row 5: stat mini-cards ───────────────────────────────────── -->
  <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;">
    {_stat_cards}
  </div>

</div>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  7. TABS  —  [Macro & Forex | Commodities | Crypto & Indices | Live TV]
# ══════════════════════════════════════════════════════════════════════════════
_all_tab_labels = [t["label"] for t in TAB_CONFIG] + ["📺 Live TV & Macro Events"]
*asset_tab_objs, tv_tab_obj = st.tabs(_all_tab_labels)

for tab_obj, tab_cfg in zip(asset_tab_objs, TAB_CONFIG):
    with tab_obj:

        # ── Asset radio selector ──────────────────────────────────────────────
        st.markdown(
            f'<p style="font-size:10px;color:#4a5060;margin:0 0 4px;'
            f'text-transform:uppercase;letter-spacing:0.6px;">'
            f'{tab_cfg["desc"]}</p>',
            unsafe_allow_html=True,
        )
        selected = st.radio(
            label            = "Select asset",
            options          = tab_cfg["assets"],
            index            = tab_cfg["assets"].index(st.session_state[tab_cfg["ss_key"]]),
            horizontal       = True,
            key              = f"radio_{tab_cfg['ss_key']}",
            label_visibility = "collapsed",
        )
        # Persist selection
        st.session_state[tab_cfg["ss_key"]] = selected

        st.markdown("<div style='height:4px'></div>", unsafe_allow_html=True)

        # ── Chart panel header ────────────────────────────────────────────────
        # Resolve asset color from HIGH_IMPACT_ASSETS or EXTRA_ASSET_META
        _meta  = HIGH_IMPACT_ASSETS.get(selected, EXTRA_ASSET_META.get(selected, {}))
        _color = _meta.get("color", "#58a6ff")
        _desc  = _meta.get("description", selected)

        st.markdown(f"""
        <div class="panel-header">
          <span>
            <span style="color:{_color};margin-right:6px;">▶</span>
            <b>{selected}</b>
            <span style="color:#4a5060;font-weight:400;margin-left:8px;
                         font-size:11px;text-transform:none;letter-spacing:0;">
              {_desc}
            </span>
          </span>
          <span style="color:#4a5060;">TradingView · RSI · MACD · 1H</span>
        </div>
        """, unsafe_allow_html=True)

        # ── TradingView Advanced Chart (full tab width) ───────────────────────
        render_advanced_chart(selected, height=540)

        st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)

        # ── Filtered news table ───────────────────────────────────────────────
        asset_news = filter_news_for_asset(news, selected)

        bull_a = sum(1 for n in asset_news if n["sentiment"] == "BULLISH")
        bear_a = sum(1 for n in asset_news if n["sentiment"] == "BEARISH")
        crit_a = sum(1 for n in asset_news if n["level"] == "CRITICAL")

        st.markdown(f"""
        <div class="panel-header" style="border-radius:6px 6px 0 0;">
          <span>
            📰 News for <b style="color:{_color};">{selected}</b>
            &nbsp;·&nbsp;
            <span style="color:#4a5060;font-weight:400;">{len(asset_news)} articles</span>
          </span>
          <span style="display:flex;gap:8px;font-size:10px;">
            <span style="color:#26de81;">▲ {bull_a} Bullish</span>
            <span style="color:#ff5555;">▼ {bear_a} Bearish</span>
            <span style="color:#ff3b3b;">⚡ {crit_a} Critical</span>
          </span>
        </div>
        """, unsafe_allow_html=True)

        st.markdown(
            render_news_table(asset_news, selected, max_rows=20),
            unsafe_allow_html=True,
        )

        # ── AI Analysis expanders for top 4 items in this tab ────────────────
        if asset_news:
            st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
            st.markdown(f"""
            <div class="panel-header" style="border-radius:6px 6px 0 0;">
              <span>🤖 AI Impact Analysis — {selected}</span>
              <span style="color:#4a5060;">top 4 events</span>
            </div>""", unsafe_allow_html=True)
            for item in asset_news[:4]:
                label = (
                    f"{item['lvl_emoji']} {item['sent_emoji']}  "
                    f"{item['title'][:68]}…" if len(item["title"]) > 68
                    else f"{item['lvl_emoji']} {item['sent_emoji']}  {item['title']}"
                )
                with st.expander(label):
                    st.markdown(item["explanation"])
                    if item.get("keywords"):
                        st.markdown(f"**Keywords:** `{'`  `'.join(item['keywords'])}`")
                    c   = item["compound"]
                    bc  = "#26de81" if c > 0 else "#ff5555" if c < 0 else "#8892a4"
                    st.markdown(
                        f'<span style="font-size:11px;color:#8892a4;">VADER compound: </span>'
                        f'<span style="color:{bc};font-weight:700;">{c:+.3f}</span>',
                        unsafe_allow_html=True,
                    )
                    if item["url"] != "#":
                        st.link_button("Read Article →", item["url"])


# ══════════════════════════════════════════════════════════════════════════════
#  7b. LIVE TV TAB  —  📺 Live TV & Macro Events
# ══════════════════════════════════════════════════════════════════════════════
with tv_tab_obj:

    # ── Helper: which trading sessions are open right now (UTC) ───────────────
    def _open_sessions() -> list:
        now_h = datetime.now(timezone.utc).hour
        return [name for name, open_h, close_h in SESSION_SCHEDULE
                if open_h <= now_h < close_h]

    open_now = _open_sessions()

    # Guard: reset if cached channel name no longer valid after dict update
    if st.session_state.tv_channel not in LIVE_TV_CHANNELS:
        st.session_state.tv_channel = list(LIVE_TV_CHANNELS.keys())[0]

    # ── 1. Glassmorphism header — ON AIR badge + live session clock ───────────
    _sp_html = ""
    for _sname, _oh, _sch in SESSION_SCHEDULE:
        _is_open = _sname in open_now
        _cls     = "session-pill open" if _is_open else "session-pill"
        _status  = "OPEN" if _is_open else f"{_oh:02d}:00–{_sch:02d}:00 UTC"
        _sp_html += f'<span class="{_cls}">{_sname}&nbsp;{_status}</span>'

    _utc_now = datetime.now(timezone.utc).strftime("%H:%M UTC")

    st.markdown(f"""
    <div class="tv-glass-panel">
      <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
        <span class="tv-on-air">ON AIR</span>
        <span style="font-size:13px;font-weight:700;color:#e8eaed;
                     letter-spacing:-0.3px;">Live Financial News</span>
        <span style="font-size:10px;color:#4a5060;">🕐 {_utc_now}</span>
      </div>
      <div class="session-row">{_sp_html}</div>
    </div>
    """, unsafe_allow_html=True)

    # ── 2. Remote control — compact label + selectbox + open button ───────────
    st.markdown('<p class="tv-remote-label">📻 TV Remote — Select Channel</p>',
                unsafe_allow_html=True)

    tv_col_sel, tv_col_btn = st.columns([5, 1], gap="small")

    with tv_col_sel:
        chosen_name = st.selectbox(
            label            = "Channel",
            options          = list(LIVE_TV_CHANNELS.keys()),
            index            = list(LIVE_TV_CHANNELS.keys()).index(
                                   st.session_state.tv_channel
                               ),
            key              = "tv_selectbox",
            label_visibility = "collapsed",
        )
        st.session_state.tv_channel = chosen_name

    ch_url = LIVE_TV_CHANNELS[chosen_name]

    with tv_col_btn:
        st.link_button(
            "📺 Open in Browser ↗",
            ch_url,
            use_container_width=True,
            help="Opens the live stream in a new browser tab",
        )

    st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)

    # ── 3. Build live news ticker text ────────────────────────────────────────
    _ticker_src = [n for n in news if n["level"] in ("CRITICAL", "HIGH")][:5]
    if not _ticker_src:
        _ticker_src = news[:5]

    _ticker_parts = []
    for _item in _ticker_src:
        _arrow = (
            '<span style="color:#26de81;font-weight:700;">▲</span>'
            if _item["sentiment"] == "BULLISH"
            else '<span style="color:#ff5555;font-weight:700;">▼</span>'
            if _item["sentiment"] == "BEARISH"
            else '<span style="color:#8892a4;">●</span>'
        )
        # Escape < > to avoid breaking the embedded HTML
        _t = (_item["title"][:95]
              .replace("<", "&lt;").replace(">", "&gt;"))
        _t += "…" if len(_item["title"]) > 95 else ""
        _s = _item.get("source", "")
        _ticker_parts.append(
            f'{_arrow}&nbsp;<b style="color:#e2e5ed;">{_t}</b>'
            f'&nbsp;&nbsp;<span style="color:#3a4255;font-size:10px;">[{_s}]</span>'
        )

    _sep     = '&nbsp;&nbsp;&nbsp;<span style="color:#58a6ff44;">◆</span>&nbsp;&nbsp;&nbsp;'
    _once    = _sep.join(_ticker_parts)
    _doubled = _once + _sep + _once   # doubled → seamless infinite loop

    # ── 4. Video player + news ticker — single components.html() ──────────────
    embed_url = _build_embed_url(ch_url)

    components.html(
        f"""
        <style>
          * {{ box-sizing: border-box; margin: 0; padding: 0; }}
          body {{
            background: transparent;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            overflow: hidden;
          }}

          /* Fixed-height video frame — 450 px keeps it compact on any screen */
          .player-frame {{
            position: relative;
            width: 100%;
            height: 450px;
            border-radius: 10px 10px 0 0;
            overflow: hidden;
            border: 1px solid rgba(88,166,255,0.20);
            border-bottom: none;
            background: #080b10;
            box-shadow: 0 4px 15px rgba(0,0,0,0.55),
                        inset 0 1px 0 rgba(255,255,255,0.04);
          }}
          .player-frame iframe {{
            position: absolute;
            top: 0; left: 0;
            width: 100%; height: 100%;
            border: none;
          }}

          /* Bloomberg-style news ticker */
          .ticker-wrap {{
            display: flex;
            align-items: center;
            overflow: hidden;
            height: 34px;
            background: rgba(8, 11, 16, 0.98);
            border: 1px solid rgba(88,166,255,0.20);
            border-top: 1px solid rgba(255,255,255,0.05);
            border-radius: 0 0 10px 10px;
          }}
          .ticker-badge {{
            flex-shrink: 0;
            display: flex;
            align-items: center;
            gap: 7px;
            padding: 0 14px;
            height: 100%;
            background: linear-gradient(90deg, #991b1b, #ef4444);
            font-size: 9px;
            font-weight: 900;
            color: #fff;
            letter-spacing: 1.2px;
            text-transform: uppercase;
            border-right: 1px solid rgba(255,255,255,0.12);
            white-space: nowrap;
          }}
          .live-dot {{
            width: 6px; height: 6px;
            border-radius: 50%;
            background: #fff;
            box-shadow: 0 0 5px #fff;
            animation: blink 1.1s ease-in-out infinite;
            flex-shrink: 0;
          }}
          @keyframes blink {{ 0%,100%{{opacity:1}} 50%{{opacity:0.15}} }}

          .ticker-track {{
            flex: 1;
            overflow: hidden;
            height: 100%;
            display: flex;
            align-items: center;
          }}
          .ticker-inner {{
            display: inline-block;
            white-space: nowrap;
            animation: scrollticker 60s linear infinite;
            font-size: 11.5px;
            color: #b8bfcc;
            line-height: 1;
            padding-left: 40px;
          }}
          .ticker-inner:hover {{
            animation-play-state: paused;
            cursor: default;
          }}
          @keyframes scrollticker {{
            from {{ transform: translateX(0%);   }}
            to   {{ transform: translateX(-50%); }}
          }}
        </style>

        <div class="player-frame">
          <iframe
            src="{embed_url}"
            allow="autoplay; encrypted-media; picture-in-picture; web-share"
            allowfullscreen
            referrerpolicy="strict-origin-when-cross-origin">
          </iframe>
        </div>

        <div class="ticker-wrap">
          <div class="ticker-badge">
            <span class="live-dot"></span>BREAKING
          </div>
          <div class="ticker-track">
            <div class="ticker-inner">{_doubled}</div>
          </div>
        </div>

        """,
        height=492,       # 450 px video + 34 px ticker + 8 px buffer — exact, no scroll
        scrolling=False,
    )

    st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)

    # ── 5. Breaking headlines digest (read while watching) ────────────────────
    watch_news = [n for n in news if n["level"] in ("CRITICAL", "HIGH")][:10]

    st.markdown(f"""
    <div class="panel-header" style="border-radius:6px 6px 0 0;">
      <span>📰 Breaking Headlines — Watch While You Stream</span>
      <span style="color:#4a5060;">
        Top {len(watch_news)} Critical / High-impact stories
      </span>
    </div>
    """, unsafe_allow_html=True)

    st.markdown(
        render_news_table(watch_news, "all assets", max_rows=10),
        unsafe_allow_html=True,
    )


# ══════════════════════════════════════════════════════════════════════════════
#  8. MARKET OVERVIEW  (full width)
# ══════════════════════════════════════════════════════════════════════════════
st.markdown("<div style='height:14px'></div>", unsafe_allow_html=True)
st.markdown("""
<div class="panel-header">
  <span>🌍 Market Overview</span>
  <span style="color:#4a5060;">Forex · Crypto · Indices · Commodities</span>
</div>""", unsafe_allow_html=True)
render_market_overview(height=520)


# ══════════════════════════════════════════════════════════════════════════════
#  9. ECONOMIC CALENDAR  (full width)
# ══════════════════════════════════════════════════════════════════════════════
st.markdown("<div style='height:14px'></div>", unsafe_allow_html=True)
st.markdown("""
<div class="panel-header">
  <span>📅 Economic Calendar</span>
  <span style="color:#4a5060;">High-impact events — US · EU · UK · JP · CN</span>
</div>""", unsafe_allow_html=True)
render_economic_calendar(height=400)


# ══════════════════════════════════════════════════════════════════════════════
#  10. FOOTER
# ══════════════════════════════════════════════════════════════════════════════
st.markdown("""
<div style="text-align:center;color:#2a2e39;font-size:11px;padding:18px 0 10px;">
  ⚠️ For educational purposes only · Not financial advice · Always DYOR
  &nbsp;·&nbsp;
  Powered by
  <a href="https://streamlit.io"               style="color:#3a4050;">Streamlit</a> ·
  <a href="https://www.tradingview.com"         style="color:#3a4050;">TradingView</a> ·
  <a href="https://vadersentiment.readthedocs.io" style="color:#3a4050;">VADER NLP</a>
</div>
""", unsafe_allow_html=True)

