# ============================================================
# config/settings.py — Central configuration for the dashboard
# ============================================================
# Secret loading priority (highest → lowest):
#
#   1. st.secrets          → Streamlit Community Cloud (dashboard UI)
#                            OR local .streamlit/secrets.toml
#   2. os.getenv / .env    → Local development via python-dotenv
#                            Also used by webhook/server.py (FastAPI),
#                            which never runs inside a Streamlit context.
#
# To deploy on Streamlit Cloud:
#   • Add each key in the app's "Settings → Secrets" panel (TOML format).
#   • Never commit .env or .streamlit/secrets.toml to Git.
# ============================================================

import os
try:
    from dotenv import load_dotenv
    load_dotenv()          # populates os.environ from .env (local dev / webhook)
except ImportError:
    pass                   # dotenv not installed — Cloud env will use st.secrets


def _get_secret(key: str, default: str = "") -> str:
    """
    Read a secret with Streamlit-Cloud-first priority.

    Order:
      1. st.secrets  — works on Streamlit Cloud and local secrets.toml
      2. os.getenv   — works with .env (local dev) and system env vars
                       (also the only option for webhook/server.py which
                        runs outside a Streamlit session)

    Never raises: falls back to *default* if the key is absent everywhere.
    """
    try:
        import streamlit as st          # lazy import — safe if st not available
        val = st.secrets.get(key, "")
        if val:
            return str(val)
    except Exception:
        pass                            # Streamlit not active or no secrets.toml
    return os.getenv(key, default)


# ── API Keys ─────────────────────────────────────────────────────────────────
NEWSAPI_KEY       = _get_secret("NEWSAPI_KEY")
FINNHUB_API_KEY   = _get_secret("FINNHUB_API_KEY")
ALPHA_VANTAGE_KEY = _get_secret("ALPHA_VANTAGE_KEY")
WEBHOOK_SECRET    = _get_secret("WEBHOOK_SECRET", "changeme")

# ── Dashboard Behaviour ───────────────────────────────────────────────────────
# These are non-sensitive — reading from env / secrets is fine either way.
REFRESH_INTERVAL  = int(_get_secret("REFRESH_INTERVAL_SECONDS") or 300)  # 5 min
MAX_NEWS_ITEMS    = int(_get_secret("MAX_NEWS_ITEMS") or 50)

# ── High-Profit Potential Asset Registry ─────────────────────────────────────
# Each asset has:
#   symbol       → TradingView symbol (used in widget embeds)
#   yfinance     → Yahoo Finance ticker (used for free price data)
#   description  → Short human-readable description
#   triggers     → Keywords that indicate this news AFFECTS this asset
#   color        → Hex color for UI chips and charts
HIGH_IMPACT_ASSETS = {
    "XAU/USD": {
        "symbol": "OANDA:XAUUSD",
        "yfinance": "GC=F",
        "description": "Gold — Safe-haven, inflation hedge, USD inverse",
        "triggers": [
            "inflation", "fed", "interest rate", "rate cut", "rate hike",
            "war", "conflict", "geopolitical", "recession", "dollar", "safe haven",
            "central bank", "gold", "treasury", "yield",
        ],
        "color": "#FFD700",
    },
    "US30": {
        "symbol": "DJ:DJI",
        "yfinance": "^DJI",
        "description": "Dow Jones 30 — US economic health indicator",
        "triggers": [
            "jobs", "nfp", "non-farm", "gdp", "earnings", "fed", "recession",
            "trade war", "tariff", "us economy", "manufacturing", "consumer",
        ],
        "color": "#2196F3",
    },
    "BTC/USD": {
        "symbol": "BINANCE:BTCUSDT",
        "yfinance": "BTC-USD",
        "description": "Bitcoin — Risk-on / digital gold hybrid",
        "triggers": [
            "crypto", "bitcoin", "btc", "regulation", "etf", "sec",
            "institutional", "inflation", "risk", "dollar weakness",
            "digital asset", "blockchain", "defi",
        ],
        "color": "#F7931A",
    },
    "EUR/USD": {
        "symbol": "FX:EURUSD",
        "yfinance": "EURUSD=X",
        "description": "EUR/USD — Fed vs ECB policy divergence play",
        "triggers": [
            "ecb", "europe", "euro", "eurozone", "dollar", "fed",
            "interest rate", "inflation", "eu gdp", "lagarde", "powell",
        ],
        "color": "#4CAF50",
    },
    "OIL/WTI": {
        "symbol": "NYMEX:CL1!",
        "yfinance": "CL=F",
        "description": "WTI Crude Oil — OPEC & geopolitical supply play",
        "triggers": [
            "opec", "oil", "crude", "energy", "middle east", "supply",
            "iran", "saudi", "russia", "petroleum", "bpd", "barrel",
        ],
        "color": "#FF5722",
    },
    "SPX500": {
        "symbol": "SP:SPX",
        "yfinance": "^GSPC",
        "description": "S&P 500 — Broad US equity market benchmark",
        "triggers": [
            "fed", "inflation", "gdp", "earnings", "jobs", "cpi",
            "recession", "soft landing", "s&p", "equity", "stock market",
        ],
        "color": "#9C27B0",
    },
    "GBP/USD": {
        "symbol": "FX:GBPUSD",
        "yfinance": "GBPUSD=X",
        "description": "Cable — BoE policy & UK economic data",
        "triggers": [
            "boe", "bank of england", "uk", "britain", "pound", "sterling",
            "brexit", "uk inflation", "uk gdp",
        ],
        "color": "#00BCD4",
    },
}

# ── NLP Keyword Impact Tiers ──────────────────────────────────────────────────
# Organized by decreasing urgency. Used to score any news article.
# The HIGHEST tier matched determines the article's impact badge.
HIGH_IMPACT_KEYWORDS = {

    # ── CRITICAL: Can move markets 1-5%+ within minutes ─────────────────────
    "CRITICAL": [
        # Fed / Central Banks
        "federal reserve", "fed rate decision", "fomc", "emergency rate",
        "rate cut surprise", "rate hike surprise", "quantitative tightening",
        # Employment
        "non-farm payroll", "nfp report", "jobs report",
        # Inflation
        "cpi report", "consumer price index", "pce data", "inflation data",
        # Energy
        "opec emergency", "oil embargo", "production cut",
        # Crisis / Black Swans
        "war declared", "military strike", "nuclear", "bank collapse",
        "banking crisis", "market crash", "circuit breaker", "lehman",
        "sovereign default", "debt ceiling",
    ],

    # ── HIGH: Significant volatility, sustained trend shift ─────────────────
    "HIGH": [
        # Monetary Policy
        "interest rate", "rate hike", "rate cut", "quantitative easing",
        "qe", "tapering", "forward guidance", "hawkish", "dovish",
        # Macro Data
        "gdp", "gross domestic product", "recession", "economic growth",
        "unemployment rate", "labor market", "jobs",
        "inflation", "deflation", "stagflation",
        # Geopolitics
        "geopolitical", "sanctions", "trade war", "tariff", "conflict",
        "military escalation", "nato",
        # Energy
        "opec+", "opec decision", "oil supply", "energy crisis",
        # Crypto
        "bitcoin etf", "crypto regulation", "sec bitcoin",
        # Central Banks
        "ecb decision", "boe decision", "boj", "pboc", "central bank",
        # Corporate
        "earnings miss", "earnings beat", "revenue guidance",
    ],

    # ── MEDIUM: Noteworthy, moderate volatility expected ────────────────────
    "MEDIUM": [
        "retail sales", "consumer confidence", "consumer spending",
        "housing data", "building permits", "home sales",
        "pmi", "purchasing managers", "manufacturing data",
        "trade balance", "current account", "balance of payments",
        "political uncertainty", "election", "government shutdown",
        "corporate earnings", "revenue", "profit warning",
        "merger", "acquisition", "ipo", "share buyback",
        "supply chain", "shortage", "inventory",
        "fed speaker", "ecb speaker", "central bank official",
    ],

    # ── LOW: Informational, minimal immediate market impact ─────────────────
    "LOW": [
        "analyst upgrade", "analyst downgrade", "price target",
        "product launch", "partnership", "hiring",
        "minor economic", "routine data", "scheduled release",
    ],
}
