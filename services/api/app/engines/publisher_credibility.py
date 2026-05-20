"""publisher_credibility — map news-article publishers to credibility tiers.

D7.c (2026-05-20) — the news ingestion pipeline (Polygon + Yahoo +
GDELT + PR wires) produces articles from a wide credibility spectrum.
The LA briefing's news block should weight independent journalism more
heavily than corporate press releases or retail opinion content.

Four tiers, each with a recommended weight + per-publisher mapping:

  TIER 1 — Investment-grade independent journalism.
    Reuters, Bloomberg, AP, Wall Street Journal, Financial Times,
    New York Times, MarketWatch (Dow Jones), CNBC. Used by
    professional analysts; meaningful editorial standards.
    DEFAULT WEIGHT: 1.0

  TIER 2 — Semi-pro financial media.
    Benzinga, Investopedia, Seeking Alpha (editor curated),
    Barron's, Forbes (staff), Business Insider, Yahoo Finance
    (when underlying byline is from a Tier 1/2 outlet).
    DEFAULT WEIGHT: 0.7

  TIER 3 — Retail / opinion / aggregator.
    Motley Fool, Investing.com, Zacks, Simply Wall St, FX Leaders,
    GuruFocus, MoneyCheck, Stocktwits. Mix of opinion + reporting;
    useful for narrative themes but should not drive material risk
    or DCF assumptions.
    DEFAULT WEIGHT: 0.4

  TIER 4 — Press wires / company-controlled.
    PRNewswire, GlobeNewswire, BusinessWire, Newsfile Corp.
    Factual (because the company published it) but issuer-
    controlled narrative. Useful for catalysts (filings, M&A,
    product launches) but not for material risk or sentiment.
    DEFAULT WEIGHT: 0.2

  TIER 0 — Unknown / unclassified.
    Anything not in the map. Treated like Tier 3 by default;
    callers can downweight further if they prefer strict gating.

Read-only utility. Pure-functional; no DB / no IO.
"""

from __future__ import annotations

import re
from typing import Any

# ── Publisher → tier map ──────────────────────────────────────────────
# Names are matched case-insensitive, with prefix matching. Order
# matters only when multiple entries could match the same string; the
# longest match wins (handled in `tier_for_publisher`).

TIER_1: set[str] = {
    "reuters",
    "bloomberg",
    "ap",
    "associated press",
    "wall street journal",
    "wsj",
    "dow jones",
    "financial times",
    "ft.com",
    "new york times",
    "nyt",
    "marketwatch",
    "cnbc",
    "the economist",
    "wall street journal online",
    "nasdaq",  # nasdaq.com — official syndication of Tier 1 wire stories
}

TIER_2: set[str] = {
    "benzinga",
    "investopedia",
    "seeking alpha",
    "barron's",
    "barrons",
    "forbes",
    "business insider",
    "yahoo finance",
    "yahoo",  # alias
    "schaeffer's investment research",
    "morningstar",
    "thestreet",
    "the street",
    "kiplinger",
    "investorplace",
    # "reuters wealth" removed — Reuters products surface as
    # publisher.name="Reuters" → Tier 1 directly; the longer-match
    # heuristic was promoting "reuters" → Tier 2 incorrectly.
}

TIER_3: set[str] = {
    "the motley fool",
    "motley fool",
    "investing.com",
    "zacks",
    "simply wall st",
    "simplywall.st",
    "fxleaders",
    "fx leaders",
    "gurufocus",
    "moneycheck",
    "stocktwits",
    "247wallst",
    "247 wall st",
    "tipranks",
    "fool.com",  # The Motley Fool's domain
    "ainvest",
    "publictr.com",
    "trefis",
    "validea",
    "shacknews",
}

TIER_4: set[str] = {
    "prnewswire",
    "pr newswire",
    "globenewswire",
    "globenewswire inc.",
    "businesswire",
    "business wire",
    "newsfile corp",
    "newsfile",
    "accesswire",
    "edgewire",
    "newswire",
    "newmediawire",
}

# Weights default — callers can override via env vars later if needed.
TIER_WEIGHTS: dict[int, float] = {
    1: 1.0,
    2: 0.7,
    3: 0.4,
    4: 0.2,
    0: 0.4,  # unknown → treat as Tier 3 by default
}


def _normalize(name: str | None) -> str:
    if not name:
        return ""
    # Handle the `polygon:Publisher Name` source format produced by
    # polygon_news._row_from_article.
    if isinstance(name, str) and name.lower().startswith("polygon:"):
        name = name.split(":", 1)[1]
    return re.sub(r"\s+", " ", str(name)).strip().lower()


def tier_for_publisher(name: str | None) -> int:
    """Return the credibility tier (1-4) for a publisher name.
    Returns 0 ("unknown") when nothing matches.

    Matching is case-insensitive + prefix-tolerant. "Reuters Wealth"
    matches Tier 1 because "reuters" is the longest prefix in T1.
    "yahoo!" matches Tier 2 via the "yahoo" entry. Whitespace is
    collapsed before matching.
    """
    norm = _normalize(name)
    if not norm:
        return 0

    # Longest-substring-of-normalized-name wins. Entry must be a
    # substring of `norm` (the publisher name we received). This avoids
    # the false promotion of short names like "reuters" matching longer
    # T2 entries like "reuters wealth" that happen to *contain* the
    # shorter name. Tiers are checked in priority order so when two
    # entries from different tiers are both substrings of the same
    # length, the higher tier wins. The publisher map is short enough
    # that O(n) is fine.
    best_tier = 0
    best_match_len = 0
    for tier, names in ((1, TIER_1), (2, TIER_2), (3, TIER_3), (4, TIER_4)):
        for entry in names:
            if entry in norm:
                if len(entry) > best_match_len:
                    best_match_len = len(entry)
                    best_tier = tier
    return best_tier


def weight_for_publisher(name: str | None) -> float:
    """Return the default weight (0-1) for a publisher name."""
    return TIER_WEIGHTS.get(tier_for_publisher(name), TIER_WEIGHTS[0])


def label_for_tier(tier: int) -> str:
    """Human-readable label rendered inline in the LA briefing."""
    return {
        1: "investment-grade",
        2: "semi-pro financial",
        3: "retail / opinion",
        4: "press wire",
        0: "unknown source",
    }.get(tier, "unknown")


def classify_article(article: dict[str, Any]) -> dict[str, Any]:
    """Annotate one news_articles_raw row with credibility metadata.

    Input: dict with at minimum a `source` field. Returns the same
    dict augmented with:
      - `credibility_tier` (int 0-4)
      - `credibility_label` (str)
      - `credibility_weight` (float)
    """
    out = dict(article)
    src = article.get("source")
    tier = tier_for_publisher(src)
    out["credibility_tier"] = tier
    out["credibility_label"] = label_for_tier(tier)
    out["credibility_weight"] = TIER_WEIGHTS.get(tier, TIER_WEIGHTS[0])
    return out
