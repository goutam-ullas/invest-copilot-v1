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
    # B1.b — specialist trade publications. Sector-specialist reporting is
    # Tier 1 within its vertical (Endpoints is the gold-standard biotech
    # newsfeed; Stat News and Fierce ditto for healthcare). These sources
    # arrive via the news_sources/specialist_rss reader where `source` is
    # set to the publisher's slug.
    "endpoints_news",
    "endpoints news",
    "stat_news",
    "stat news",
    "fierce_biotech",
    "fierce biotech",
    "fierce_pharma",
    "fierce pharma",
    "modern_healthcare",
    "modern healthcare",
    "american_banker",
    "american banker",
    "reuters_health",
    "reuters_business",
    "oil_price",
    "oilprice",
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

# ── Publisher domain → tier map ───────────────────────────────────────
# The GDELT + Google News pipelines carry the underlying publisher
# domain (reuters.com, bloomberg.com, etc.) rather than a human-readable
# publisher name. This map is consulted FIRST in `classify_article()`
# when an article has `publisher_domain` set, so a Reuters article
# arriving via GDELT (source='gdelt', publisher_domain='reuters.com')
# correctly resolves to Tier 1 instead of falling through as Tier 0.
#
# Subdomains match by suffix: "uk.reuters.com" → reuters.com → 1.
DOMAIN_TIER_MAP: dict[str, int] = {
    # Tier 1
    "reuters.com":       1,
    "bloomberg.com":     1,
    "apnews.com":        1,
    "ap.org":            1,
    "wsj.com":           1,
    "ft.com":            1,
    "nytimes.com":       1,
    "cnbc.com":          1,
    "marketwatch.com":   1,
    "economist.com":     1,
    "nasdaq.com":        1,
    "dowjones.com":      1,
    # B1.b — specialist trade pubs. Each is Tier 1 within its vertical;
    # articles ingested by specialist_rss arrive with publisher.name set
    # to the slug (handled by the name map above) AND the URL contains
    # the domain (handled here).
    "endpts.com":        1,
    "statnews.com":      1,
    "fiercebiotech.com": 1,
    "fiercepharma.com":  1,
    "modernhealthcare.com": 1,
    "americanbanker.com":   1,
    "oilprice.com":      1,
    # Tier 2
    "benzinga.com":      2,
    "barrons.com":       2,
    "businessinsider.com": 2,
    "forbes.com":        2,
    "morningstar.com":   2,
    "investopedia.com":  2,
    "thestreet.com":     2,
    "kiplinger.com":     2,
    "investorplace.com": 2,
    "yahoo.com":         2,
    "finance.yahoo.com": 2,
    "seekingalpha.com":  2,
    # Tier 3
    "fool.com":          3,
    "investing.com":     3,
    "zacks.com":         3,
    "simplywall.st":     3,
    "gurufocus.com":     3,
    "stocktwits.com":    3,
    "tipranks.com":      3,
    "247wallst.com":     3,
    "publictr.com":      3,
    "trefis.com":        3,
    "validea.com":       3,
    "ainvest.com":       3,
    # Tier 4
    "prnewswire.com":    4,
    "globenewswire.com": 4,
    "businesswire.com":  4,
    "newsfilecorp.com":  4,
    "accesswire.com":    4,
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


def _normalize_domain(raw: str | None) -> str:
    """Normalize a publisher domain to its registrable suffix form.
    Strips leading www., lower-cases, and drops protocol/path remnants
    if any leaked through. Returns '' when input is empty."""
    if not raw:
        return ""
    d = str(raw).strip().lower()
    if "://" in d:
        d = d.split("://", 1)[1]
    if "/" in d:
        d = d.split("/", 1)[0]
    if d.startswith("www."):
        d = d[4:]
    return d


def tier_for_domain(domain: str | None) -> int:
    """Return the credibility tier (1-4) for a publisher domain.

    Matches by suffix so subdomains route correctly:
        'uk.reuters.com'      → reuters.com    → 1
        'finance.yahoo.com'   → finance.yahoo.com (explicit) or
                                yahoo.com via suffix              → 2

    Returns 0 when nothing matches.
    """
    d = _normalize_domain(domain)
    if not d:
        return 0
    # Exact-match first (handles entries like 'finance.yahoo.com' which
    # we want to score independently of plain yahoo.com).
    if d in DOMAIN_TIER_MAP:
        return DOMAIN_TIER_MAP[d]
    # Suffix-match: walk up the domain ladder. 'uk.reuters.com' →
    # 'reuters.com'.
    parts = d.split(".")
    while len(parts) > 1:
        parts = parts[1:]
        suffix = ".".join(parts)
        if suffix in DOMAIN_TIER_MAP:
            return DOMAIN_TIER_MAP[suffix]
    return 0


def weight_for_domain(domain: str | None) -> float:
    """Return the default weight (0-1) for a publisher domain."""
    return TIER_WEIGHTS.get(tier_for_domain(domain), TIER_WEIGHTS[0])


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

    Resolution order (first match wins):
      1. `publisher_domain` — the canonical T1 signal carried by GDELT
         and Google News articles (e.g. 'reuters.com', 'bloomberg.com').
      2. Polygon's `publisher.name` from `polygon_metadata` (e.g.
         'Reuters', 'Benzinga'). Set by polygon_news._row_from_article.
      3. The legacy `source` field (e.g. 'polygon:Reuters', 'gdelt',
         'yahoo:rss'). Kept for back-compat with rows ingested before
         publisher_domain was added.

    Returns the input dict augmented with:
      - `credibility_tier` (int 0-4)
      - `credibility_label` (str)
      - `credibility_weight` (float)
    """
    out = dict(article)
    tier = 0

    # 1. Domain lookup (canonical T1 signal)
    domain = article.get("publisher_domain")
    if domain:
        tier = tier_for_domain(domain)

    # 2. Polygon publisher.name (in polygon_metadata)
    if tier == 0:
        md = article.get("polygon_metadata") or {}
        pub_name = None
        if isinstance(md, dict):
            pub = md.get("publisher") or {}
            if isinstance(pub, dict):
                pub_name = pub.get("name")
        if pub_name:
            tier = tier_for_publisher(pub_name)

    # 3. Legacy source field
    if tier == 0:
        tier = tier_for_publisher(article.get("source"))

    out["credibility_tier"] = tier
    out["credibility_label"] = label_for_tier(tier)
    out["credibility_weight"] = TIER_WEIGHTS.get(tier, TIER_WEIGHTS[0])
    return out
