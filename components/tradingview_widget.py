# ============================================================
# components/tradingview_widget.py — TradingView Widget Layer
# ============================================================
# FIX: All charts now use explicit pixel heights + overflow:hidden
#      so they render at the correct size inside Streamlit columns.
# ============================================================

import streamlit.components.v1 as components

# ── Symbol Map: Dashboard name → TradingView symbol ─────────────────────────
# Rules for free-tier symbol access:
#   OANDA:xxxxx  → CFD quotes, always available on free TradingView
#   TVC:xxxxx    → TradingView's own data feed, always free
#   BINANCE:xxx  → Crypto spot/perp, always free
#
# PREMIUM symbols that require a TradingView paid plan (DO NOT USE):
#   DJ:DJI, SP:SPX, NASDAQ:NDX  → require subscription
#   NYMEX:CL1!, COMEX:GC1!      → exchange-licensed futures
#   FOREXCOM:GER40, FOREXCOM:UK100 → premium data feeds
TV_SYMBOL_MAP = {
    "XAU/USD":  "OANDA:XAUUSD",       # Gold — OANDA CFD (free)
    "US30":     "OANDA:US30USD",       # Dow Jones 30 — was DJ:DJI (premium)
    "BTC/USD":  "BINANCE:BTCUSDT",     # Bitcoin — Binance spot (free)
    "EUR/USD":  "OANDA:EURUSD",        # Euro — OANDA (free)
    "OIL/WTI":  "TVC:USOIL",           # WTI Crude — was NYMEX:CL1! (premium)
    "SPX500":   "OANDA:SPX500USD",     # S&P 500 — was SP:SPX (premium)
    "GBP/USD":  "OANDA:GBPUSD",        # Cable — OANDA (free)
    "ETH/USD":  "BINANCE:ETHUSDT",     # Ethereum — Binance spot (free)
    # ── Added for Macro/Forex tab ─────────────────────────────────────────────
    "USD/JPY":  "OANDA:USDJPY",        # Dollar/Yen — OANDA (free)
    # ── Added for Crypto & Indices tab ───────────────────────────────────────
    "NAS100":   "OANDA:NAS100USD",     # NASDAQ 100 — was NASDAQ:NDX (premium)
}


def render_ticker_tape() -> None:
    """Slim scrolling live-price ticker tape — full page width."""
    html = """
    <div style="width:100%; background:#0d1117;">
    <div class="tradingview-widget-container">
      <div class="tradingview-widget-container__widget"></div>
      <script type="text/javascript"
        src="https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js" async>
      {
        "symbols":[
          {"proName":"OANDA:XAUUSD",      "title":"Gold"},
          {"proName":"BINANCE:BTCUSDT",   "title":"BTC"},
          {"proName":"BINANCE:ETHUSDT",   "title":"ETH"},
          {"proName":"OANDA:EURUSD",      "title":"EUR/USD"},
          {"proName":"OANDA:GBPUSD",      "title":"GBP/USD"},
          {"proName":"OANDA:US30USD",     "title":"US30"},
          {"proName":"OANDA:SPX500USD",   "title":"S&P 500"},
          {"proName":"OANDA:NAS100USD",   "title":"NASDAQ"},
          {"proName":"TVC:USOIL",         "title":"WTI Oil"},
          {"proName":"OANDA:USDJPY",      "title":"USD/JPY"},
          {"proName":"BINANCE:SOLUSDT",   "title":"SOL"},
          {"proName":"TVC:GOLD",          "title":"Gold Spot"}
        ],
        "showSymbolLogo":true,
        "isTransparent":true,
        "displayMode":"adaptive",
        "colorTheme":"dark",
        "locale":"en"
      }
      </script>
    </div>
    </div>
    """
    components.html(html, height=54, scrolling=False)


def render_advanced_chart(asset_name: str, height: int = 620) -> None:
    """
    Full-size TradingView Advanced Chart.
    KEY FIX: outer div uses explicit px height + overflow:hidden so the
    iframe fills the space correctly inside a Streamlit column.
    """
    tv_symbol = TV_SYMBOL_MAP.get(asset_name, "OANDA:XAUUSD")
    uid = asset_name.replace("/", "_").replace(" ", "_")

    html = f"""
    <div style="
        width:100%;
        height:{height}px;
        overflow:hidden;
        border-radius:6px;
        border:1px solid #21262d;
        background:#0d1117;">
      <div class="tradingview-widget-container" style="width:100%; height:100%;">
        <div class="tradingview-widget-container__widget"
             style="width:100%; height:100%;"></div>
        <script type="text/javascript"
          src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js"
          async>
        {{
          "autosize": true,
          "symbol": "{tv_symbol}",
          "interval": "60",
          "timezone": "Etc/UTC",
          "theme": "dark",
          "style": "1",
          "locale": "en",
          "backgroundColor": "rgba(13,17,23,1)",
          "gridColor": "rgba(33,38,45,0.6)",
          "enable_publishing": false,
          "hide_top_toolbar": false,
          "hide_legend": false,
          "save_image": true,
          "calendar": false,
          "studies": ["STD;RSI","STD;MACD"],
          "container_id": "tv_adv_{uid}"
        }}
        </script>
      </div>
    </div>
    """
    # Pass height + small buffer so Streamlit iframe doesn't clip
    components.html(html, height=height + 4, scrolling=False)


def render_mini_chart(asset_name: str, height: int = 180) -> None:
    """Compact sparkline tile for the watchlist grid."""
    tv_symbol = TV_SYMBOL_MAP.get(asset_name, "OANDA:XAUUSD")
    html = f"""
    <div style="width:100%; height:{height}px; overflow:hidden;
                border-radius:6px; border:1px solid #21262d; background:#0d1117;">
      <div class="tradingview-widget-container" style="width:100%; height:100%;">
        <div class="tradingview-widget-container__widget"></div>
        <script type="text/javascript"
          src="https://s3.tradingview.com/external-embedding/embed-widget-mini-symbol-overview.js"
          async>
        {{
          "symbol": "{tv_symbol}",
          "width": "100%",
          "height": "{height}",
          "locale": "en",
          "dateRange": "1D",
          "colorTheme": "dark",
          "isTransparent": true,
          "autosize": true
        }}
        </script>
      </div>
    </div>
    """
    components.html(html, height=height + 4, scrolling=False)


def render_market_overview(height: int = 520) -> None:
    """Tabbed market overview — Forex / Crypto / Indices / Commodities."""
    html = f"""
    <div style="width:100%; height:{height}px; overflow:hidden;
                border-radius:6px; border:1px solid #21262d; background:#0d1117;">
      <div class="tradingview-widget-container" style="width:100%; height:100%;">
        <div class="tradingview-widget-container__widget"></div>
        <script type="text/javascript"
          src="https://s3.tradingview.com/external-embedding/embed-widget-market-overview.js"
          async>
        {{
          "colorTheme":"dark","dateRange":"1D","showChart":true,
          "locale":"en","isTransparent":true,"showSymbolLogo":true,
          "width":"100%","height":"{height}",
          "plotLineColorGrowing":"rgba(41,98,255,1)",
          "plotLineColorFalling":"rgba(41,98,255,1)",
          "gridLineColor":"rgba(42,46,57,0.3)",
          "scaleFontColor":"rgba(219,219,219,1)",
          "belowLineFillColorGrowing":"rgba(41,98,255,0.08)",
          "belowLineFillColorFalling":"rgba(41,98,255,0.08)",
          "belowLineFillColorGrowingBottom":"rgba(41,98,255,0)",
          "belowLineFillColorFallingBottom":"rgba(41,98,255,0)",
          "symbolActiveColor":"rgba(41,98,255,0.12)",
          "tabs":[
            {{"title":"Forex","symbols":[
              {{"s":"OANDA:EURUSD",  "d":"EUR/USD"}},
              {{"s":"OANDA:GBPUSD",  "d":"GBP/USD"}},
              {{"s":"OANDA:USDJPY",  "d":"USD/JPY"}},
              {{"s":"OANDA:AUDUSD",  "d":"AUD/USD"}},
              {{"s":"OANDA:XAUUSD",  "d":"Gold"}}
            ]}},
            {{"title":"Crypto","symbols":[
              {{"s":"BINANCE:BTCUSDT","d":"Bitcoin"}},
              {{"s":"BINANCE:ETHUSDT","d":"Ethereum"}},
              {{"s":"BINANCE:SOLUSDT","d":"Solana"}},
              {{"s":"BINANCE:BNBUSDT","d":"BNB"}}
            ]}},
            {{"title":"Indices","symbols":[
              {{"s":"OANDA:US30USD",    "d":"Dow Jones 30"}},
              {{"s":"OANDA:SPX500USD",  "d":"S&P 500"}},
              {{"s":"OANDA:NAS100USD",  "d":"NASDAQ 100"}},
              {{"s":"TVC:DEU40",        "d":"DAX 40"}}
            ]}},
            {{"title":"Commodities","symbols":[
              {{"s":"TVC:USOIL",        "d":"WTI Crude"}},
              {{"s":"TVC:GOLD",         "d":"Gold Spot"}},
              {{"s":"TVC:NATURALGAS",   "d":"Nat. Gas"}},
              {{"s":"TVC:SILVER",       "d":"Silver"}}
            ]}}
          ]
        }}
        </script>
      </div>
    </div>
    """
    components.html(html, height=height + 4, scrolling=False)


def render_economic_calendar(height: int = 400) -> None:
    """Upcoming high-impact economic events calendar."""
    html = f"""
    <div style="width:100%; height:{height}px; overflow:hidden;
                border-radius:6px; border:1px solid #21262d; background:#0d1117;">
      <div class="tradingview-widget-container" style="width:100%; height:100%;">
        <div class="tradingview-widget-container__widget"></div>
        <script type="text/javascript"
          src="https://s3.tradingview.com/external-embedding/embed-widget-events.js"
          async>
        {{
          "colorTheme":"dark","isTransparent":true,
          "width":"100%","height":"{height}","locale":"en",
          "importanceFilter":"0,1",
          "countryFilter":"us,eu,gb,jp,cn,ca,au"
        }}
        </script>
      </div>
    </div>
    """
    components.html(html, height=height + 4, scrolling=False)
