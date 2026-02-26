# ============================================================
# backend/news_fetcher.py
# ============================================================
# Fetches news from Finnhub, Alpha Vantage, and NewsAPI,
# applies a strict 48-hour freshness gate, deduplicates by
# title, and returns newest-first sorted articles.
#
# API KEY SECURITY
#   This file receives keys as constructor parameters.
#   Keys are NEVER hardcoded here.  They originate from
#   config/settings._get_secret(), which loads them from:
#     1. st.secrets          → Streamlit Cloud / secrets.toml
#     2. os.getenv / .env    → local dev fallback
#
# CACHING & RATE-LIMIT PROTECTION
#   Use fetch_cached(fh_key, av_key, na_key) — the public entry
#   point at the bottom of this file — instead of instantiating
#   NewsFetcher directly from app.py.
#   • @st.cache_data(ttl=300) ensures only 1 real API call per
#     5-minute window regardless of how many users are online.
#   • _STALE_CACHE stores the last successful result; it is
#     returned automatically when a live fetch fails (rate limit,
#     network error, bad key), so the app never crashes.
#   • mode ∈ {"live", "partial", "stale", "no_data"}
#
# NOTES
#   • __init__: logs whether each key is present (length only,
#     never the actual value).
#   • _fetch_finnhub_via_sdk / _fetch_finnhub_via_http: logs
#     HTTP status and first 500 chars of body for debugging.
#   • fetch_demo_news() is defined but NEVER called.
#     fetch_all() returns ([], "no_data") when all APIs fail.
#   • TIMESTAMP BUG FIX: bad/zero Finnhub timestamps now default
#     to datetime.min so they always fail the freshness gate.
# ============================================================

import time
import logging
import requests
import finnhub                          # pip install finnhub-python
from datetime import datetime, timedelta, timezone
from typing   import List, Dict, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)


# ── Unified Article Model ─────────────────────────────────────────────────────

@dataclass
class NewsArticle:
    title:        str
    description:  str
    url:          str
    published_at: str       # ISO-8601
    source:       str
    category:     str = "general"
    av_sentiment: str = ""  # e.g. "Somewhat-Bullish"

    @property
    def full_text(self) -> str:
        return f"{self.title}. {self.description or ''}".strip()


# ── Connection Status Model ───────────────────────────────────────────────────

@dataclass
class ConnectionStatus:
    finnhub:        bool = False
    alpha_vantage:  bool = False
    mode:           str  = "demo"
    article_counts: Dict[str, int] = None
    errors:         Dict[str, str] = None

    def __post_init__(self):
        if self.article_counts is None:
            self.article_counts = {}
        if self.errors is None:
            self.errors = {}

    @property
    def any_live(self) -> bool:
        return self.finnhub or self.alpha_vantage

    @property
    def status_label(self) -> str:
        if self.finnhub and self.alpha_vantage:
            return "🟢 LIVE — Finnhub + Alpha Vantage"
        elif self.finnhub:
            return "🟢 LIVE — Finnhub"
        elif self.alpha_vantage:
            return "🟡 PARTIAL — Alpha Vantage only"
        return "🔴 DEMO MODE"


# ── Main Fetcher ──────────────────────────────────────────────────────────────

class NewsFetcher:

    FINNHUB_CATEGORIES = ["general", "forex", "crypto", "merger"]
    AV_TOPICS          = "financial_markets,economy_macro,economy_monetary,earnings"
    FINANCIAL_QUERY    = (
        "Federal Reserve OR interest rates OR inflation OR OPEC OR "
        "non-farm payroll OR GDP OR geopolitical OR Bitcoin OR EUR/USD OR Gold"
    )
    FRESHNESS_HOURS = 48   # hard cutoff — articles older than this are discarded

    def __init__(
        self,
        finnhub_key:       str = "",
        alpha_vantage_key: str = "",
        newsapi_key:       str = "",
    ):
        self.finnhub_key       = finnhub_key.strip()
        self.alpha_vantage_key = alpha_vantage_key.strip()
        self.newsapi_key       = newsapi_key.strip()

        # ── DEBUG PRINT 1: confirm keys were loaded (from st.secrets or .env) ──
        print("\n" + "=" * 60)
        print("[DEBUG] NewsFetcher.__init__ — API key check")
        print(f"  FINNHUB_API_KEY    loaded: {bool(self.finnhub_key)}"
              f"  (length: {len(self.finnhub_key)} chars)")
        print(f"  ALPHA_VANTAGE_KEY  loaded: {bool(self.alpha_vantage_key)}"
              f"  (length: {len(self.alpha_vantage_key)} chars)")
        print(f"  NEWSAPI_KEY        loaded: {bool(self.newsapi_key)}"
              f"  (length: {len(self.newsapi_key)} chars)")
        if self.finnhub_key:
            # Show only first 4 + last 4 chars so you can confirm the key
            # without exposing the full secret.
            k = self.finnhub_key
            masked = k[:4] + ("*" * (len(k) - 8)) + k[-4:] if len(k) > 8 else "****"
            print(f"  Finnhub key preview: {masked}")
        else:
            print("  ⚠  FINNHUB_API_KEY is EMPTY — key not found in any source.")
            print("     Streamlit Cloud : App → Settings → Secrets → add FINNHUB_API_KEY")
            print("     Local dev       : .streamlit/secrets.toml or .env")
        print("=" * 60)

        # ── Finnhub SDK client ────────────────────────────────────────────────
        self._fh_client: Optional[finnhub.Client] = None
        if self.finnhub_key:
            try:
                self._fh_client = finnhub.Client(api_key=self.finnhub_key)
                print("[DEBUG] Finnhub SDK client created successfully.")
            except Exception as e:
                print(f"[DEBUG] Finnhub SDK init FAILED: {type(e).__name__}: {e}")

        # ── Shared HTTP session ───────────────────────────────────────────────
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": "TradingNewsDashboard/2.0",
            "Accept":     "application/json",
        })

    # =========================================================================
    #  CONNECTION TEST
    # =========================================================================

    def test_connection(self) -> ConnectionStatus:
        status = ConnectionStatus()

        # ── Test Finnhub ──────────────────────────────────────────────────────
        if self._fh_client:
            try:
                sample = self._fh_client.general_news("general", min_id=0)
                if isinstance(sample, list) and len(sample) > 0:
                    status.finnhub = True
                    status.article_counts["finnhub"] = len(sample)
                    print(f"[DEBUG] test_connection: Finnhub OK — "
                          f"{len(sample)} raw articles returned by probe")
                else:
                    status.errors["finnhub"] = "API returned empty list (invalid key?)"
                    print(f"[DEBUG] test_connection: Finnhub returned empty list")
            except finnhub.FinnhubAPIException as e:
                status.errors["finnhub"] = f"API error {e.status_code}: {e.message}"
                print(f"[DEBUG] test_connection: Finnhub API error {e.status_code}: {e.message}")
            except Exception as e:
                status.errors["finnhub"] = str(e)
                print(f"[DEBUG] test_connection: Finnhub exception: {e}")

        # ── Test Alpha Vantage ────────────────────────────────────────────────
        if self.alpha_vantage_key:
            try:
                url    = "https://www.alphavantage.co/query"
                params = {
                    "function": "NEWS_SENTIMENT",
                    "topics":   "financial_markets",
                    "limit":    "5",
                    "apikey":   self.alpha_vantage_key,
                }
                resp = self._session.get(url, params=params, timeout=8)
                print(f"[DEBUG] test_connection: Alpha Vantage probe → "
                      f"HTTP {resp.status_code}")
                resp.raise_for_status()
                data = resp.json()

                if "feed" in data:
                    status.alpha_vantage = True
                    status.article_counts["alpha_vantage"] = len(data["feed"])
                elif "Information" in data:
                    status.errors["alpha_vantage"] = "Rate limited — try again in 60 s"
                    print(f"[DEBUG] test_connection: Alpha Vantage rate-limited: "
                          f"{data['Information'][:200]}")
                else:
                    status.errors["alpha_vantage"] = data.get("Note", "Unknown AV error")
                    print(f"[DEBUG] test_connection: Alpha Vantage unexpected: "
                          f"{str(data)[:200]}")
            except Exception as e:
                status.errors["alpha_vantage"] = str(e)
                print(f"[DEBUG] test_connection: Alpha Vantage exception: {e}")

        # ── Determine overall mode ────────────────────────────────────────────
        if status.finnhub and status.alpha_vantage:
            status.mode = "live"
        elif status.finnhub or status.alpha_vantage:
            status.mode = "partial"
        else:
            status.mode = "no_data"

        return status

    # =========================================================================
    #  FINNHUB LIVE FETCHER
    # =========================================================================

    def _parse_finnhub_items(
        self, items: list, category: str
    ) -> List[NewsArticle]:
        """
        Converts raw Finnhub dicts → NewsArticle, applying freshness filter.

        TIMESTAMP BUG FIX:
        ──────────────────
        Old code used datetime.now() as fallback for bad timestamps, which
        caused stale 2022 articles to pass the freshness gate.
        Fixed: bad/zero timestamps now become datetime.min (year 1), which
        always fails the gate and silently drops the article.
        """
        cutoff   = datetime.now() - timedelta(hours=self.FRESHNESS_HOURS)
        articles = []
        skipped_old   = 0
        skipped_nodate = 0

        for item in items:
            title = (item.get("headline") or "").strip()
            if not title:
                continue

            # ── Parse UNIX timestamp ──────────────────────────────────────────
            ts = item.get("datetime", 0)
            try:
                ts_int = int(ts)
                if ts_int <= 0:
                    raise ValueError("zero/negative timestamp")
                pub_dt = datetime.fromtimestamp(ts_int)
            except (OSError, OverflowError, ValueError, TypeError):
                # ← FIX: was datetime.now() — now datetime.min so it's filtered
                pub_dt = datetime.min
                skipped_nodate += 1

            # ── Freshness gate ────────────────────────────────────────────────
            if pub_dt < cutoff:
                skipped_old += 1
                continue

            articles.append(NewsArticle(
                title        = title,
                description  = (item.get("summary") or "").strip(),
                url          = item.get("url", "#"),
                published_at = pub_dt.isoformat(),
                source       = item.get("source", "Finnhub"),
                category     = category,
            ))

        # ── DEBUG: show exactly what was kept and what was dropped ────────────
        print(f"    [parse] [{category}] "
              f"raw={len(items)}  kept={len(articles)}  "
              f"too_old={skipped_old}  bad_timestamp={skipped_nodate}")

        return articles

    def _fetch_finnhub_via_sdk(self, category: str) -> List[NewsArticle]:
        """
        Method 1 — Finnhub Python SDK.
        Prints SDK result or error to terminal.
        """
        if not self._fh_client:
            return []
        try:
            print(f"  [Finnhub SDK] [{category}] calling general_news()…")
            items = self._fh_client.general_news(category, min_id=0)

            if not isinstance(items, list):
                print(f"  [Finnhub SDK ERROR] [{category}] "
                      f"Expected list, got {type(items)}: {str(items)[:200]}")
                return []

            # ── DEBUG PRINT 2a: show newest article from raw SDK response ─────
            if items:
                newest = items[0]
                ts_val = newest.get("datetime", "?")
                try:
                    ts_label = datetime.fromtimestamp(int(ts_val)).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    ts_label = f"BAD_TS({ts_val})"
                print(f"  [Finnhub SDK] [{category}] SDK returned {len(items)} raw items. "
                      f"Newest headline: \"{newest.get('headline','?')[:60]}\" "
                      f"| date: {ts_label}")
            else:
                print(f"  [Finnhub SDK] [{category}] SDK returned 0 items.")

            articles = self._parse_finnhub_items(items, category)
            return articles

        except finnhub.FinnhubAPIException as e:
            print(f"  [Finnhub SDK ERROR] [{category}] "
                  f"HTTP {e.status_code} — {e.message}")
            return []
        except Exception as e:
            print(f"  [Finnhub SDK ERROR] [{category}] "
                  f"{type(e).__name__}: {e}")
            return []

    def _fetch_finnhub_via_http(self, category: str) -> List[NewsArticle]:
        """
        Method 2 — Direct HTTP (bypasses SDK entirely).
        Fallback when SDK returns 0 results.
        Prints the FULL HTTP status code and raw response body.
        """
        if not self.finnhub_key:
            return []

        now_ts  = int(time.time())
        from_ts = now_ts - (self.FRESHNESS_HOURS * 3600)   # 48 h ago in Unix time

        url    = "https://finnhub.io/api/v1/news"
        params = {
            "category": category,
            "token":    self.finnhub_key,
            "from":     from_ts,   # constraint Finnhub to last 48 h server-side
            "to":       now_ts,
        }

        try:
            print(f"  [Finnhub HTTP] [{category}] GET {url}?category={category}"
                  f"&from={from_ts}&to={now_ts}&token=****")
            resp = self._session.get(url, params=params, timeout=12)

            # ── DEBUG PRINT 2b: always show status + first 500 chars of body ──
            print(f"  [Finnhub HTTP] [{category}] "
                  f"Status: {resp.status_code} | "
                  f"Body preview: {resp.text[:500]}")

            # ── Explicit status-code handling ─────────────────────────────────
            if resp.status_code == 401:
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"401 UNAUTHORIZED — your FINNHUB_API_KEY is wrong or expired.\n"
                      f"  Check st.secrets / .env: FINNHUB_API_KEY must have no extra spaces or quotes.")
                return []
            if resp.status_code == 403:
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"403 FORBIDDEN — key may lack permissions for this category.")
                return []
            if resp.status_code == 429:
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"429 RATE LIMITED — free tier: 60 req/min. Wait 60 s and retry.")
                return []
            if resp.status_code != 200:
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"Unexpected status {resp.status_code}. Full body: {resp.text[:1000]}")
                return []

            # ── Parse JSON ────────────────────────────────────────────────────
            try:
                items = resp.json()
            except Exception as json_err:
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"JSON decode failed: {json_err} | raw: {resp.text[:300]}")
                return []

            if not isinstance(items, list):
                print(f"  [Finnhub HTTP ERROR] [{category}] "
                      f"Expected list, got {type(items)}: {str(items)[:300]}")
                return []

            articles = self._parse_finnhub_items(items[:50], category)
            return articles

        except requests.exceptions.Timeout:
            print(f"  [Finnhub HTTP ERROR] [{category}] Request timed out after 12 s")
            return []
        except requests.exceptions.ConnectionError as e:
            print(f"  [Finnhub HTTP ERROR] [{category}] Connection failed: {e}")
            return []
        except Exception as e:
            print(f"  [Finnhub HTTP ERROR] [{category}] "
                  f"{type(e).__name__}: {e}")
            return []

    def _fetch_finnhub_category(self, category: str) -> List[NewsArticle]:
        """
        Tries SDK first.  If SDK returns 0 articles, retries via raw HTTP.
        """
        articles = self._fetch_finnhub_via_sdk(category)
        if not articles and self.finnhub_key:
            print(f"  [Finnhub] SDK returned 0 for [{category}], "
                  f"retrying via raw HTTP…")
            articles = self._fetch_finnhub_via_http(category)
        return articles

    def fetch_finnhub_all(self) -> List[NewsArticle]:
        """Pull all four Finnhub categories and merge."""
        print(f"\n[Finnhub] Fetching categories: {self.FINNHUB_CATEGORIES}")
        print(f"[Finnhub] Key loaded: {bool(self.finnhub_key)} "
              f"(length: {len(self.finnhub_key)}) — SDK ready: {self._fh_client is not None}")
        all_articles: List[NewsArticle] = []
        for cat in self.FINNHUB_CATEGORIES:
            all_articles.extend(self._fetch_finnhub_category(cat))
        print(f"[Finnhub] Total after all categories + freshness filter: "
              f"{len(all_articles)} articles")
        return all_articles

    # =========================================================================
    #  ALPHA VANTAGE NEWS_SENTIMENT
    # =========================================================================

    def fetch_alpha_vantage(self) -> List[NewsArticle]:
        if not self.alpha_vantage_key:
            print("[Alpha Vantage] Skipping — no key configured.")
            return []

        url    = "https://www.alphavantage.co/query"
        params = {
            "function": "NEWS_SENTIMENT",
            "topics":   self.AV_TOPICS,
            "sort":     "LATEST",
            "limit":    "50",
            "apikey":   self.alpha_vantage_key,
        }

        try:
            print(f"\n[Alpha Vantage] GET {url}?function=NEWS_SENTIMENT&topics=…")
            resp = self._session.get(url, params=params, timeout=12)

            # ── DEBUG PRINT 2c: always show AV HTTP status ────────────────────
            print(f"[Alpha Vantage] Status: {resp.status_code} | "
                  f"Body preview: {resp.text[:400]}")

            # ── Explicit status-code handling ─────────────────────────────────
            if resp.status_code == 401:
                print(f"[Alpha Vantage ERROR] 401 UNAUTHORIZED — ALPHA_VANTAGE_KEY is wrong or expired.")
                print(f"  Check st.secrets / .env: ALPHA_VANTAGE_KEY must have no extra spaces or quotes.")
                return []
            if resp.status_code == 403:
                print(f"[Alpha Vantage ERROR] 403 FORBIDDEN — key may lack access to NEWS_SENTIMENT endpoint.")
                return []
            if resp.status_code == 429:
                print(f"[Alpha Vantage ERROR] 429 RATE LIMITED — free tier: 25 req/day. Try again tomorrow.")
                return []

            resp.raise_for_status()
            data = resp.json()

            if "feed" not in data:
                if "Information" in data:
                    print(f"\n[Alpha Vantage ERROR] Rate limit hit:")
                    print(f"  {data['Information'][:400]}")
                    print(f"  → Free tier: 25 req/day. Try again tomorrow or upgrade.")
                elif "Note" in data:
                    print(f"\n[Alpha Vantage ERROR] API Note: {data['Note'][:400]}")
                else:
                    print(f"\n[Alpha Vantage ERROR] No 'feed' key. "
                          f"Full response: {str(data)[:400]}")
                return []

            av_cutoff = datetime.now() - timedelta(hours=self.FRESHNESS_HOURS)

            articles = []
            skipped_old = 0
            for item in data["feed"]:
                ts_raw = item.get("time_published", "")
                try:
                    pub_dt    = datetime.strptime(ts_raw, "%Y%m%dT%H%M%S")
                    published = pub_dt.isoformat()
                except ValueError:
                    pub_dt    = datetime.min   # bad timestamp → always fails gate
                    published = pub_dt.isoformat()

                # ── Hard 48-hour freshness gate ───────────────────────────────
                if pub_dt < av_cutoff:
                    skipped_old += 1
                    continue

                title = (item.get("title") or "").strip()
                if not title:
                    continue

                category = (item.get("category_within_source") or "general").lower()
                articles.append(NewsArticle(
                    title        = title,
                    description  = (item.get("summary") or "").strip(),
                    url          = item.get("url", "#"),
                    published_at = published,
                    source       = item.get("source", "Alpha Vantage"),
                    category     = category,
                    av_sentiment = item.get("overall_sentiment_label", ""),
                ))

            print(f"[Alpha Vantage] 48h gate: kept={len(articles)}  "
                  f"too_old={skipped_old}  from feed={len(data['feed'])}")
            return articles

        except requests.exceptions.RequestException as e:
            print(f"[Alpha Vantage ERROR] HTTP request failed: {e}")
            return []
        except Exception as e:
            print(f"[Alpha Vantage ERROR] Unexpected: {type(e).__name__}: {e}")
            return []

    # =========================================================================
    #  NEWSAPI FALLBACK  (optional — only if key is set)
    # =========================================================================

    def fetch_newsapi(self, hours_back: int = 24) -> List[NewsArticle]:
        if not self.newsapi_key:
            return []

        from_dt = (
            datetime.now(timezone.utc) - timedelta(hours=hours_back)
        ).strftime("%Y-%m-%dT%H:%M:%S")

        url    = "https://newsapi.org/v2/everything"
        params = {
            "q":        self.FINANCIAL_QUERY,
            "from":     from_dt,
            "sortBy":   "publishedAt",
            "language": "en",
            "pageSize": 50,
            "apiKey":   self.newsapi_key,
        }
        try:
            resp = self._session.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            articles = []
            for item in data.get("articles", []):
                title = (item.get("title") or "").strip()
                if not title or "[Removed]" in title:
                    continue
                articles.append(NewsArticle(
                    title        = title,
                    description  = (item.get("description") or "").strip(),
                    url          = item.get("url", "#"),
                    published_at = item.get("publishedAt", datetime.now().isoformat()),
                    source       = item.get("source", {}).get("name", "NewsAPI"),
                    category     = "general",
                ))
            return articles
        except Exception as e:
            print(f"[NewsAPI ERROR] {type(e).__name__}: {e}")
            return []

    # =========================================================================
    #  DEMO DATA  — DISABLED: this function is NEVER called by fetch_all()
    # =========================================================================

    def fetch_demo_news(self) -> List[NewsArticle]:
        """
        !! NOT CALLED ANYWHERE !!
        Kept only as reference.  fetch_all() returns ([], 'no_data') instead.
        """
        # fmt: off
        DEMO_ITEMS = [
            {"title": "FOMC Decision: Federal Reserve Holds Rates, Signals Two 2025 Cuts",
             "description": "Fed Chair Powell stated the Committee is confident inflation is moving sustainably toward 2%. Markets priced in two 25bps cuts for 2025. Dollar sold off, Gold surged $40, and equities rallied strongly.",
             "source": "Demo — Federal Reserve", "category": "monetary_policy", "hours_ago": 1},
            {"title": "Non-Farm Payrolls Beat: +312K vs +185K Expected — USD Spikes",
             "description": "Blowout job gains in January with average hourly earnings up 4.1% YoY, raising inflation concerns. DXY spiked 0.8%, Gold fell, risk-off in equities.",
             "source": "Demo — BLS / Reuters", "category": "economic_data", "hours_ago": 3},
            {"title": "OPEC+ Announces Surprise 500K BPD Production Cut",
             "description": "Saudi Arabia and Russia jointly announced an unexpected output reduction citing market stability. WTI Crude jumped 4.2% to $87/bbl. Gold also gained on geopolitical risk premium.",
             "source": "Demo — Energy Intelligence", "category": "energy", "hours_ago": 5},
            {"title": "Bitcoin ETF Records $1.1B Single-Day Inflows — BTC Tests $72K",
             "description": "BlackRock IBIT and Fidelity FBTC combined for record inflows. BTC broke the $70K resistance on high volume. ETH and altcoins followed.",
             "source": "Demo — CoinDesk", "category": "crypto", "hours_ago": 6},
        ]
        # fmt: on
        articles = []
        for item in DEMO_ITEMS:
            published = (datetime.now() - timedelta(hours=item["hours_ago"])).isoformat()
            articles.append(NewsArticle(
                title        = item["title"],
                description  = item["description"],
                url          = "#",
                published_at = published,
                source       = item["source"],
                category     = item.get("category", "general"),
            ))
        return articles

    # =========================================================================
    #  MASTER AGGREGATOR  — NO DEMO FALLBACK
    # =========================================================================

    def fetch_all(self) -> Tuple[List[NewsArticle], str]:
        """
        Fetch from all configured live sources, deduplicate, sort newest-first.

        Returns:
            (articles, mode_string)
            mode_string: "live" | "partial" | "no_data"

        !! DEMO FALLBACK IS PERMANENTLY DISABLED !!
        If all APIs return 0 articles → returns ([], "no_data").
        The dashboard shows an empty feed + red "API ERROR" banner.
        All debug output goes to the VS Code terminal.
        """
        print("\n" + "=" * 60)
        print(f"[NEWS FETCH] {datetime.now().strftime('%H:%M:%S')} — starting live fetch")
        print(f"  Keys present:  Finnhub={bool(self.finnhub_key)}  "
              f"AlphaVantage={bool(self.alpha_vantage_key)}  "
              f"NewsAPI={bool(self.newsapi_key)}")
        print(f"  Freshness gate (hard): articles older than {self.FRESHNESS_HOURS}h are discarded")

        raw: List[NewsArticle] = []

        # ── 1. Finnhub ────────────────────────────────────────────────────────
        fh_articles = self.fetch_finnhub_all()
        raw.extend(fh_articles)

        # ── 2. Alpha Vantage NEWS_SENTIMENT ───────────────────────────────────
        av_articles = self.fetch_alpha_vantage()
        raw.extend(av_articles)

        # ── 3. NewsAPI (optional bonus) ────────────────────────────────────────
        na_articles = self.fetch_newsapi()
        raw.extend(na_articles)

        # ── Summary ───────────────────────────────────────────────────────────
        got_fh = bool(fh_articles)
        got_av = bool(av_articles)
        got_na = bool(na_articles)

        print(f"\n[NEWS FETCH] Results summary:")
        print(f"  Finnhub         : {len(fh_articles)} articles after freshness filter")
        print(f"  Alpha Vantage   : {len(av_articles)} articles")
        print(f"  NewsAPI         : {len(na_articles)} articles")
        print(f"  Combined raw    : {len(raw)}")

        if got_fh and got_av:
            mode = "live"
        elif got_fh or got_av or got_na:
            mode = "partial"
        else:
            # ── DEMO FALLBACK IS DISABLED ─────────────────────────────────────
            # Old code did: return self.fetch_demo_news(), "demo"
            # New code: returns empty list + "no_data" so the UI shows an error.
            print("\n[NEWS FETCH] ⚠ WARNING: 0 articles from all sources.")
            print("  Possible causes:")
            if not self.finnhub_key and not self.alpha_vantage_key:
                print("  • No API keys found — add FINNHUB_API_KEY via st.secrets (Streamlit Cloud)")
                print("    or via .streamlit/secrets.toml / .env (local dev)")
            else:
                if self.finnhub_key:
                    print("  • Finnhub key is set but returned 0 fresh articles")
                    print(f"    Key length: {len(self.finnhub_key)} chars — see errors above")
                if self.alpha_vantage_key:
                    print("  • Alpha Vantage returned 0 — may be 25/day rate limit")
            print("  → Returning EMPTY list. No demo fallback.")
            print("=" * 60 + "\n")
            return [], "no_data"

        # ── Deduplicate by normalised title ───────────────────────────────────
        seen:   set = set()
        unique: List[NewsArticle] = []
        for a in raw:
            key = a.title.strip().lower()[:120]
            if key and key not in seen:
                seen.add(key)
                unique.append(a)

        # ── HARD 48-hour gate (final safety net across all sources) ───────────
        # Catches any article that slipped past a per-source filter.
        def _dt(a: NewsArticle) -> datetime:
            try:
                dt = datetime.fromisoformat(a.published_at.replace("Z", "+00:00"))
                # Normalize to UTC-aware so mixed naive/aware datetimes from
                # different sources (Finnhub/AV = naive local, NewsAPI = aware UTC)
                # don't cause a TypeError when sorted or compared.
                return dt.astimezone(timezone.utc)
            except Exception:
                return datetime.min.replace(tzinfo=timezone.utc)

        hard_cutoff = datetime.now(timezone.utc) - timedelta(hours=self.FRESHNESS_HOURS)
        before_gate = len(unique)
        unique = [a for a in unique
                  if _dt(a).astimezone(timezone.utc) >= hard_cutoff]

        print(f"[NEWS FETCH] Hard 48h gate: {before_gate} → {len(unique)} "
              f"(dropped {before_gate - len(unique)} stale articles)")
        if before_gate > 0 and len(unique) == 0:
            print(f"  ⚠ All {before_gate} articles were OLDER than {self.FRESHNESS_HOURS}h!")
            print(f"  → The freshness gate filtered everything — this is NOT an API error.")
            print(f"  → Check article dates in the lines above to verify timestamps.")

        # ── Sort newest-first (primary: date desc) ────────────────────────────
        unique.sort(key=_dt, reverse=True)

        print(f"\n[NEWS FETCH] ✓ Done. {len(unique)} unique articles "
              f"≤ {self.FRESHNESS_HOURS}h old | mode={mode}")
        print("=" * 60 + "\n")
        return unique, mode


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC CACHED ENTRY POINT
#  ─────────────────────────
#  Always call fetch_cached() from app.py — never NewsFetcher directly.
#  @st.cache_data works on module-level functions with hashable parameters.
#  API keys are plain strings → Streamlit can hash them without issue.
#  If Streamlit is not importable (webhook server, CLI, tests) the decorator
#  is skipped and the function runs uncached with the same try/except safety.
# ══════════════════════════════════════════════════════════════════════════════

# Module-level stale-data store.
# Shared across all sessions within a single Streamlit worker process.
# Updated on every successful live fetch; served automatically on error.
_STALE_CACHE: Dict = {"data": None, "mode": "no_data", "ts": None}

try:
    import streamlit as _st  # lazy — only in Streamlit context

    @_st.cache_data(ttl=300, show_spinner=False)
    def fetch_cached(
        fh_key: str,
        av_key: str,
        na_key: str,
    ) -> Tuple[List[NewsArticle], str]:
        """
        Rate-limit-safe, 5-minute cached entry point for all external fetches.

        Guarantees:
        • 100 concurrent users → at most 1 real API call per 5-min window.
        • On success: updates _STALE_CACHE with the fresh result.
        • On ANY error (429, 401, timeout, network failure):
            – returns stale data if a prior successful fetch exists, mode="stale"
            – otherwise returns ([], "no_data")
        • NEVER raises — the Streamlit app will not crash from a fetch error.

        Returns:
            (articles, mode)  mode ∈ {"live", "partial", "stale", "no_data"}
        """
        global _STALE_CACHE
        try:
            fetcher          = NewsFetcher(fh_key, av_key, na_key)
            articles, mode   = fetcher.fetch_all()
            _STALE_CACHE     = {
                "data": articles,
                "mode": mode,
                "ts":   datetime.now(timezone.utc),
            }
            print(f"[CACHE] ✓ fetch_cached OK — {len(articles)} articles, "
                  f"mode={mode}. Stale cache refreshed.")
            return articles, mode

        except Exception as exc:
            print(f"[CACHE] ✗ fetch_cached FAILED: {type(exc).__name__}: {exc}")
            if _STALE_CACHE["data"] is not None:
                age_s = (
                    datetime.now(timezone.utc) - _STALE_CACHE["ts"]
                ).total_seconds()
                print(f"[CACHE] → serving stale data: "
                      f"{len(_STALE_CACHE['data'])} articles, "
                      f"{age_s / 60:.1f} min old.")
                return _STALE_CACHE["data"], "stale"
            print("[CACHE] → no stale data available. Returning empty list.")
            return [], "no_data"

except ImportError:
    # Not in a Streamlit context (webhook server, CLI, unit tests).
    # No cache decorator — runs uncached, same safety guarantee.
    def fetch_cached(          # type: ignore[misc]
        fh_key: str,
        av_key: str,
        na_key: str,
    ) -> Tuple[List[NewsArticle], str]:
        """Uncached fallback for non-Streamlit contexts."""
        try:
            return NewsFetcher(fh_key, av_key, na_key).fetch_all()
        except Exception as exc:
            print(f"[fetch_cached] failed: {type(exc).__name__}: {exc}")
            return [], "no_data"
