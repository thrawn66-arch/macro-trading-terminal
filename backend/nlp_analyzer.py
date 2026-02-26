# ============================================================
# backend/nlp_analyzer.py — NLP Impact Scoring Engine
# ============================================================
# Three-layer analysis pipeline (no GPU required):
#
#   Layer 1 → Keyword Impact Tier
#              Scans article text for 80+ financial trigger words.
#              Assigns CRITICAL / HIGH / MEDIUM / LOW.
#
#   Layer 2 → VADER Sentiment
#              Finance-enhanced rule-based sentiment model.
#              Assigns BULLISH / BEARISH / NEUTRAL + confidence score.
#
#   Layer 3 → Asset Impact Mapper
#              Uses per-asset rule sets to determine which instruments
#              are affected and in which DIRECTION (up/down).
#              Critically: generates a human-readable WHY explanation.
# ============================================================

import logging
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

logger = logging.getLogger(__name__)


# ── Output Data Model ─────────────────────────────────────────────────────────

@dataclass
class AssetImpact:
    """Directional impact on a single trading instrument."""
    name:       str           # e.g. "XAU/USD"
    direction:  str           # BULLISH | BEARISH | NEUTRAL
    emoji:      str           # 📈 / 📉 / ↔️
    color:      str           # hex color for UI
    reason:     str           # WHY this asset is affected
    trigger:    str           # which keyword triggered this


@dataclass
class ImpactScore:
    """
    Complete NLP analysis result for one news article.
    Attached to every NewsArticle before rendering.
    """
    level:           str              # CRITICAL | HIGH | MEDIUM | LOW
    score:           float            # 0.0 – 1.0  (urgency / magnitude)
    sentiment:       str              # BULLISH | BEARISH | NEUTRAL
    vader_compound:  float            # Raw VADER score (-1 to +1)
    affected_assets: List[AssetImpact]
    explanation:     str              # Human-readable markdown summary
    keywords:        List[str]        # Top matched trigger keywords

    @property
    def badge_color(self) -> str:
        return {
            "CRITICAL": "#FF3B3B",
            "HIGH":     "#FF8C00",
            "MEDIUM":   "#FFA500",
            "LOW":      "#4CAF50",
        }.get(self.level, "#808080")

    @property
    def sentiment_emoji(self) -> str:
        return {"BULLISH": "📈", "BEARISH": "📉", "NEUTRAL": "↔️"}.get(self.sentiment, "↔️")

    @property
    def level_emoji(self) -> str:
        return {"CRITICAL": "⚡", "HIGH": "🔥", "MEDIUM": "⚠️", "LOW": "ℹ️"}.get(self.level, "")


# ── Per-Asset Directional Rule Sets ──────────────────────────────────────────
# For each asset, define:
#   bullish_triggers  → keywords that push price UP
#   bearish_triggers  → keywords that push price DOWN
#   note              → standing explanation of WHY this asset reacts
#
# This is the core "market knowledge" layer that answers:
# "WHY does a Fed rate cut push Gold up?"

ASSET_RULES: Dict[str, Dict] = {
    "XAU/USD": {
        "bullish_triggers": [
            "rate cut", "dovish", "quantitative easing", "qe", "stimulus",
            "recession", "inflation", "stagflation", "conflict", "war",
            "geopolitical", "safe haven", "dollar weakness", "uncertainty",
            "crisis", "banking crisis", "yield curve",
        ],
        "bearish_triggers": [
            "rate hike", "hawkish", "tightening", "dollar strength",
            "risk on", "jobs beat", "strong employment", "economic growth",
            "real yields rise", "fed rate hike",
        ],
        "note": (
            "Gold is the ultimate **safe-haven asset**. It rises when:\n"
            "• Real interest rates fall (Fed cutting or inflation rising)\n"
            "• Geopolitical risk elevates (wars, sanctions, crises)\n"
            "• Dollar weakens (inverse correlation ~-0.7)\n"
            "• Recession fear spikes (flight to safety)"
        ),
    },
    "BTC/USD": {
        "bullish_triggers": [
            "bitcoin etf", "institutional", "adoption", "rate cut", "inflation",
            "dollar weakness", "stimulus", "qe", "etf inflow",
            "crypto rally", "sec approves", "etf approval", "digital gold",
        ],
        "bearish_triggers": [
            "sec", "regulation ban", "crypto ban", "hawkish", "tightening",
            "risk off", "crash", "hack", "fraud", "exchange collapse",
            "china ban", "tax crypto",
        ],
        "note": (
            "Bitcoin acts as **digital gold + risk-on asset** — context determines which:\n"
            "• In high-inflation macro: trades like Gold (store of value)\n"
            "• In risk-on rallies: trades with equities (beta asset)\n"
            "• ETF approval/institutional flows are standalone bullish catalysts\n"
            "• Regulatory crackdowns are major bearish overhangs"
        ),
    },
    "EUR/USD": {
        "bullish_triggers": [
            "ecb hike", "ecb hawkish", "euro strength", "dollar weakness",
            "fed cut", "fed dovish", "eurozone growth", "risk on",
            "us recession", "dollar selling",
        ],
        "bearish_triggers": [
            "ecb cut", "ecb dovish", "dollar strength", "fed hike",
            "fed hawkish", "eurozone recession", "energy crisis europe",
            "eu geopolitical risk", "euro weakness",
        ],
        "note": (
            "EUR/USD is primarily driven by **Fed vs ECB policy divergence**:\n"
            "• Fed cuts faster than ECB → USD weakens → EUR/USD ↑\n"
            "• ECB cuts faster than Fed → EUR weakens → EUR/USD ↓\n"
            "• Eurozone energy shocks (Middle East conflict) → EUR ↓\n"
            "• Risk-on environment typically supports EUR/USD"
        ),
    },
    "US30": {
        "bullish_triggers": [
            "rate cut", "stimulus", "jobs beat", "gdp beat", "earnings beat",
            "risk on", "economic growth", "consumer spending", "china stimulus",
            "soft landing", "dovish fed",
        ],
        "bearish_triggers": [
            "recession", "rate hike", "hawkish", "earnings miss", "gdp miss",
            "trade war", "tariff", "banking crisis", "stagflation",
            "inflation hot", "consumer confidence down",
        ],
        "note": (
            "The **Dow Jones 30** reflects US blue-chip corporate health:\n"
            "• Rate cuts → lower borrowing costs → higher equity valuations\n"
            "• Strong jobs/GDP → confident consumers → higher earnings\n"
            "• Trade wars directly hurt multinational earnings\n"
            "• Banking crises trigger credit tightening → equity selloff"
        ),
    },
    "OIL/WTI": {
        "bullish_triggers": [
            "opec cut", "production cut", "supply disruption", "middle east",
            "iran", "saudi", "russia supply", "demand surge",
            "geopolitical oil", "strait of hormuz", "embargo",
        ],
        "bearish_triggers": [
            "opec increase", "production increase", "demand decline",
            "recession", "oversupply", "iran nuclear deal",
            "us shale", "strategic reserve release",
        ],
        "note": (
            "WTI Crude Oil is driven by **OPEC supply + geopolitical risk**:\n"
            "• OPEC production cuts → supply deficit → price ↑\n"
            "• Middle East conflict → Strait of Hormuz risk → price ↑\n"
            "• Global recession → demand drops → price ↓\n"
            "• US shale ramp-up → supply glut → price ↓"
        ),
    },
    "SPX500": {
        "bullish_triggers": [
            "rate cut", "stimulus", "earnings beat", "gdp growth",
            "soft landing", "employment strong", "consumer confidence",
            "dovish fed", "risk on",
        ],
        "bearish_triggers": [
            "recession", "stagflation", "rate hike", "banking crisis",
            "trade war", "earnings miss", "gdp contraction",
            "hawkish fed", "credit crunch",
        ],
        "note": (
            "The **S&P 500** is the broadest US equity benchmark:\n"
            "• Earnings growth + easy monetary policy → sustained rally\n"
            "• Fed rate path is the single biggest driver of valuations\n"
            "• S&P is more rate-sensitive than Dow due to tech weighting\n"
            "• Recession fear triggers multiple compression (P/E contraction)"
        ),
    },
    "GBP/USD": {
        "bullish_triggers": [
            "boe hike", "boe hawkish", "uk growth", "dollar weakness",
            "fed cut", "uk inflation beat", "pound strength",
        ],
        "bearish_triggers": [
            "boe cut", "boe dovish", "uk recession", "dollar strength",
            "fed hike", "uk political risk", "bank of england cut",
        ],
        "note": (
            "**GBP/USD (Cable)** is driven by BoE vs Fed divergence:\n"
            "• UK inflation staying high → BoE holds/hikes → GBP ↑\n"
            "• UK recession signals → BoE cuts aggressively → GBP ↓\n"
            "• US dollar direction is the dominant external driver"
        ),
    },
}


# ── Main Analyzer ─────────────────────────────────────────────────────────────

class NLPAnalyzer:
    """
    Runs the full three-layer NLP pipeline on a NewsArticle.

    Usage:
        analyzer = NLPAnalyzer()
        score = analyzer.analyze(article.full_text, article.title)
        print(score.level, score.explanation)
    """

    def __init__(self):
        self.vader = SentimentIntensityAnalyzer()
        self._enhance_vader_lexicon()
        logger.info("NLPAnalyzer initialized (VADER + keyword engine ready)")

    def _enhance_vader_lexicon(self):
        """
        Extend VADER's default lexicon with finance-specific terms.
        VADER was trained on social media; these additions improve
        accuracy for financial headlines.
        """
        financial_terms = {
            # Strong bullish signals
            "bullish":      3.5,
            "rally":        2.8,
            "surge":        2.5,
            "soar":         2.5,
            "beat":         1.8,
            "outperform":   2.0,
            "record high":  3.0,
            "rate cut":     2.5,
            "stimulus":     2.2,
            "easing":       1.8,
            "dovish":       2.0,
            "soft landing": 2.5,
            "jobs added":   2.0,
            "gdp growth":   2.0,
            "etf approval": 2.5,

            # Strong bearish signals
            "crash":        -3.5,
            "collapse":     -3.5,
            "crisis":       -3.0,
            "default":      -3.5,
            "recession":    -2.8,
            "contraction":  -2.2,
            "rate hike":    -2.0,
            "tightening":   -1.8,
            "hawkish":      -2.2,
            "miss":         -1.8,
            "disappointing": -2.0,
            "war":          -3.0,
            "conflict":     -2.0,
            "sanctions":    -2.5,
            "stagflation":  -3.2,
            "hot cpi":      -2.5,
            "bank run":     -3.8,

            # Neutral but contextually important
            "unchanged":    0.0,
            "hold":         0.1,
            "steady":       0.2,
            "as expected":  0.3,
        }
        self.vader.lexicon.update(financial_terms)

    # ── Public API ────────────────────────────────────────────────────────────

    def analyze(self, text: str, title: str = "") -> ImpactScore:
        """
        Run the full three-layer analysis on article text.

        Args:
            text:  Article body / description
            title: Article headline (given extra weight)

        Returns:
            ImpactScore with level, sentiment, affected assets, and explanation
        """
        # Lowercase combined text for matching
        combined = f"{title} {text}".lower()

        # Layer 1: Keyword impact tier
        level, score, keywords = self._keyword_impact(combined)

        # Layer 2: VADER sentiment
        sentiment, compound = self._run_vader(combined)

        # Layer 3: Asset impact mapping
        affected = self._map_assets(combined, sentiment)

        # Layer 4: Generate explanation
        explanation = self._build_explanation(title, level, sentiment, affected, keywords)

        return ImpactScore(
            level           = level,
            score           = score,
            sentiment       = sentiment,
            vader_compound  = compound,
            affected_assets = affected,
            explanation     = explanation,
            keywords        = keywords[:6],
        )

    # ── Layer 1: Keyword Tier ─────────────────────────────────────────────────

    def _keyword_impact(self, text: str) -> Tuple[str, float, List[str]]:
        """
        Match text against HIGH_IMPACT_KEYWORDS tiers.
        Returns (tier_name, score_0_to_1, matched_keywords).
        """
        from config.settings import HIGH_IMPACT_KEYWORDS

        tier_rank  = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
        base_score = {"CRITICAL": 0.90, "HIGH": 0.70, "MEDIUM": 0.45, "LOW": 0.20}

        best_tier  = "LOW"
        matched    = []

        for tier, keywords in HIGH_IMPACT_KEYWORDS.items():
            for kw in keywords:
                if kw.lower() in text:
                    matched.append(kw)
                    if tier_rank[tier] > tier_rank[best_tier]:
                        best_tier = tier

        # Bonus score for multiple matches (max 1.0)
        score = min(1.0, base_score[best_tier] + len(set(matched)) * 0.015)

        return best_tier, round(score, 3), list(dict.fromkeys(matched))  # dedup, preserve order

    # ── Layer 2: VADER Sentiment ──────────────────────────────────────────────

    def _run_vader(self, text: str) -> Tuple[str, float]:
        """
        Run VADER and map compound score to BULLISH/BEARISH/NEUTRAL.
        Thresholds tuned for financial headlines (slightly tighter than default).
        """
        scores   = self.vader.polarity_scores(text)
        compound = scores["compound"]

        if compound >= 0.12:
            return "BULLISH", compound
        elif compound <= -0.12:
            return "BEARISH", compound
        else:
            return "NEUTRAL", compound

    # ── Layer 3: Asset Mapper ─────────────────────────────────────────────────

    def _map_assets(self, text: str, overall_sentiment: str) -> List[AssetImpact]:
        """
        For each registered asset, check whether this article's text contains
        any of that asset's keyword triggers. If so, determine the direction
        using the asset-specific bullish/bearish rule sets.
        """
        from config.settings import HIGH_IMPACT_ASSETS

        impacts: List[AssetImpact] = []

        for asset_name, asset_cfg in HIGH_IMPACT_ASSETS.items():
            # Check if asset's general triggers appear in text
            general_triggers = asset_cfg.get("triggers", [])
            triggered_by     = next((t for t in general_triggers if t in text), None)

            # Also match on asset name itself (e.g. "gold", "bitcoin")
            asset_aliases = [
                asset_name.lower(),
                asset_name.lower().replace("/", ""),
                asset_name.split("/")[0].lower(),
            ]
            name_hit = any(alias in text for alias in asset_aliases)

            if not (triggered_by or name_hit):
                continue  # Not relevant to this asset

            # Determine directional bias using per-asset rules
            rules     = ASSET_RULES.get(asset_name, {})
            bull_hits = sum(1 for t in rules.get("bullish_triggers", []) if t in text)
            bear_hits = sum(1 for t in rules.get("bearish_triggers", []) if t in text)

            if bull_hits > bear_hits:
                direction = "BULLISH"
                emoji     = "📈"
            elif bear_hits > bull_hits:
                direction = "BEARISH"
                emoji     = "📉"
            else:
                # Tie-break: fall back to overall article sentiment
                direction = overall_sentiment
                emoji     = {"BULLISH": "📈", "BEARISH": "📉", "NEUTRAL": "↔️"}.get(
                    overall_sentiment, "↔️"
                )

            impacts.append(AssetImpact(
                name      = asset_name,
                direction = direction,
                emoji     = emoji,
                color     = asset_cfg.get("color", "#808080"),
                reason    = rules.get("note", "Correlated with this event type."),
                trigger   = triggered_by or asset_aliases[0],
            ))

        return impacts

    # ── Layer 4: Explanation Generator ───────────────────────────────────────

    def _build_explanation(
        self,
        title:      str,
        level:      str,
        sentiment:  str,
        assets:     List[AssetImpact],
        keywords:   List[str],
    ) -> str:
        """
        Compose a structured, markdown-formatted explanation that answers:
        1. How significant is this event?
        2. What is the overall market tone?
        3. Which specific assets are affected, and WHY?
        """
        level_desc = {
            "CRITICAL": "⚡ **CRITICAL EVENT** — This is a major market catalyst with potential for 1-5%+ moves across multiple asset classes within minutes of release.",
            "HIGH":     "🔥 **HIGH IMPACT** — This event carries significant weight and is likely to drive sustained directional moves in correlated assets.",
            "MEDIUM":   "⚠️ **MEDIUM IMPACT** — Noteworthy event with moderate market implications; watch for follow-through if it confirms existing trends.",
            "LOW":      "ℹ️ **LOW IMPACT** — Limited immediate market effect; may be useful for building a broader macro narrative.",
        }

        sentiment_desc = {
            "BULLISH": "The overall tone is **risk-on / bullish** — expect buying pressure in risk assets.",
            "BEARISH": "The overall tone is **risk-off / bearish** — expect selling pressure and flight to safety.",
            "NEUTRAL": "The overall tone is **mixed/neutral** — market reaction may depend on context and positioning.",
        }

        lines = [
            level_desc.get(level, ""),
            "",
            sentiment_desc.get(sentiment, ""),
        ]

        if keywords:
            top_kw = "`, `".join(keywords[:5])
            lines += ["", f"**Key drivers detected:** `{top_kw}`"]

        if assets:
            lines += ["", "---", "### Asset Impact Breakdown", ""]
            for a in assets[:5]:
                direction_label = {
                    "BULLISH": f"📈 **{a.name}** — Likely to move **UP**",
                    "BEARISH": f"📉 **{a.name}** — Likely to move **DOWN**",
                    "NEUTRAL": f"↔️ **{a.name}** — Direction unclear",
                }.get(a.direction, f"↔️ **{a.name}**")

                lines.append(direction_label)
                # Add the standing "why" explanation for this asset
                for reason_line in a.reason.split("\n"):
                    lines.append(f"> {reason_line}")
                lines.append("")
        else:
            lines += [
                "",
                "*No specific high-impact assets identified for this article. "
                "It may have broader macro relevance.*",
            ]

        return "\n".join(lines)
