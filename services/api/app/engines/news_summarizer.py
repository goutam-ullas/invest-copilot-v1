"""news_summarizer — render the per-symbol news context block for the
Lead Analyst briefing.

D7.d (2026-05-20) — closes the LA's news-blindness gap. The original
AAPL/PYPL/RBLX failure had the LA reasoning from a 7-month-old 10-K
tariff risk while the actual tariff resolution had been in news flow
for months. This module:

1. Pulls recent articles for a symbol from `news_articles_raw` (last
   90 days by default).
2. Filters by credibility tier (Tier 4 PR wires excluded by default;
   callers can opt in via `include_pr_wires=True`).
3. Aggregates Polygon `insights[]` per-ticker sentiment into a
   bullish/bearish/neutral count.
4. Picks the top N most-recent + highest-credibility articles for the
   LA briefing's narrative block, with date + publisher + tier label
   + insight one-liner.

Returns plain text suitable for splicing into
`quant_briefing.to_llm_context()` as a `## RECENT NEWS (last 90 days)`
section, or `None` when no news exists (graceful degradation — the
briefing renders the rest without the block).

Engine pattern: returns `dict | None`, never raises. No LLM calls.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .news_sources._textutil import strip_html
from .publisher_credibility import (
    classify_article,
    label_for_tier,
)

log = logging.getLogger(__name__)

_DEFAULT_LOOKBACK_DAYS = 90
_DEFAULT_TOP_N = 6  # top N articles surfaced in narrative block
_MIN_HEADLINE_LEN = 15  # filter out feed garbage

# Split a related_symbols_hint into its constituent tickers. The DB stores
# this field in several shapes depending on the ingest source:
#   - a single bare symbol     "AAPL"
#   - a comma-joined list      "INTC,AAPL,NVDA"   (Polygon — order = relevance)
#   - a JSON-array stringified  '["AAPL","MSFT"]'
#   - occasionally space- or pipe-delimited
# We normalize all of them to an ordered, upper-cased token list. The FIRST
# token is treated as the article's PRIMARY subject symbol.
_HINT_SPLIT_RE = re.compile(r"[,\s|/]+")


def parse_hint_symbols(hint: Any) -> list[str]:
    """Return the ordered list of tickers in a related_symbols_hint, upper-cased.
    Handles bare / comma-joined / JSON-array / space-delimited forms. Never
    raises; returns [] on empty / unparseable input."""
    if not hint:
        return []
    s = str(hint).strip()
    if not s:
        return []
    # JSON-array form: '["AAPL","MSFT"]'
    if s.startswith("[") and s.endswith("]"):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return [str(t).strip().upper() for t in arr if str(t).strip()]
        except Exception:
            pass
    toks = [t.strip().upper() for t in _HINT_SPLIT_RE.split(s.strip("[]\"' ")) if t.strip()]
    # Drop stray quote/bracket residue from sloppy stringifications.
    return [re.sub(r"[^A-Z0-9.\-]", "", t) for t in toks if re.sub(r"[^A-Z0-9.\-]", "", t)]


def symbol_in_hint(hint: Any, symbol: str) -> bool:
    """Token-EXACT membership test — `symbol` must be a whole token in the hint,
    not a substring. Fixes the `LIKE '%GOOG%'` class of false positives where
    GOOG matched GOOGL, or AAPL matched an article whose hint merely *listed*
    AAPL among many tickers under a different primary subject."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    return sym in parse_hint_symbols(hint)


def is_primary_symbol(hint: Any, symbol: str) -> bool:
    """True when `symbol` is the PRIMARY (first-listed) ticker in the hint.
    Polygon orders related symbols by relevance, so the first token is the
    article's main subject. Used to pin a *cited* news source to the subject
    symbol — an AAPL claim must never cite an Intel-primary article."""
    sym = (symbol or "").strip().upper()
    toks = parse_hint_symbols(hint)
    return bool(toks) and toks[0] == sym


def headline_about_symbol(headline: Any, symbol: str, *, strict: bool = False) -> bool:
    """Content-relevance guard for a *cited* article. Even with token-exact +
    primary-pinned hints, some feeds (e.g. Yahoo's per-symbol RSS) mistag an
    off-topic piece under the symbol — an "Intel Has Tripled" article surfaced
    under related_symbols_hint='AAPL', an XRP/crypto piece under 'JPM'. Resolve
    the company names the headline actually NAMES (via company_name_index) and
    require the subject to be one of them; also drop "Forget {X}, buy {Y}"
    dismissive pieces.

    `strict=False` (briefing path): keep when NO company is recognized (don't
    over-filter generic items). `strict=True` (cited/ledger path): the headline
    MUST name this company — generic / off-topic pieces are dropped, because a
    cited source demands precision over recall."""
    sym = (symbol or "").strip().upper()
    h = str(headline or "")
    if not h:
        return False
    # "Forget Apple: buy this other stock instead" — never cite as evidence.
    if re.match(r"^\s*forget\s+", h, re.IGNORECASE):
        return False
    try:
        from .company_name_index import match_companies_in_text
        matched = match_companies_in_text(h)
    except Exception:
        # Index unavailable — keep (lenient) unless strict demands a positive
        # match we can't produce.
        return not strict
    if not matched:
        return not strict  # nothing recognized: keep only on the lenient path
    return sym in matched


def get_recent_news(
    symbol: str,
    *,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
    include_pr_wires: bool = False,
    limit: int = 200,
    require_primary: bool = False,
) -> list[dict[str, Any]]:
    """Pull recent news articles for a symbol.

    Filters:
      - `published_at` within lookback window
      - `related_symbols_hint` contains the symbol as a WHOLE TOKEN (the SQL
        `LIKE` is only a coarse index prefilter; the authoritative match is the
        Python token-exact `symbol_in_hint` check below — this closes the
        `%GOOG%`→GOOGL / cross-symbol bleed bug)
      - when `require_primary=True`, the symbol must be the first-listed
        (primary subject) ticker — used when picking a single article to CITE
      - headline length >= _MIN_HEADLINE_LEN
      - if include_pr_wires=False, drops Tier 4 publishers

    Returns articles annotated with credibility_tier/label/weight,
    sorted newest-first.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            # SQLite stores published_at as TEXT — cast for date math.
            # PG also stores it as TEXT in our deploy (per earlier probe),
            # so cast there too.
            since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
            rows = conn.execute(
                text(
                    """
                    SELECT id, url, source, headline, body_excerpt,
                           published_at, related_symbols_hint, polygon_metadata,
                           publisher_domain,
                           full_text
                    FROM news_articles_raw
                    WHERE published_at >= :since
                      AND related_symbols_hint LIKE :pat
                      AND LENGTH(headline) >= :min_hl
                    ORDER BY published_at DESC
                    LIMIT :lim
                    """
                ),
                {
                    "since": since,
                    "pat": f"%{sym}%",
                    "min_hl": _MIN_HEADLINE_LEN,
                    "lim": int(limit),
                },
            ).fetchall()
    except Exception as e:
        log.warning("get_recent_news(%s) failed: %s", sym, e)
        return []

    out: list[dict[str, Any]] = []
    for r in rows:
        hint = r[6]
        # Authoritative token-exact match — the SQL LIKE above is only a coarse
        # index prefilter. Reject rows where `sym` is a mere substring of some
        # OTHER ticker (GOOG vs GOOGL) or where the article merely lists `sym`
        # among many tickers but is primarily about a different company.
        if not symbol_in_hint(hint, sym):
            continue
        if require_primary:
            # Cited-source path: pin to the subject AND verify the headline is
            # genuinely about it (catches feed mistags like an Intel article
            # under an AAPL hint).
            if not is_primary_symbol(hint, sym):
                continue
            if not headline_about_symbol(r[3], sym):
                continue
        polygon_md_raw = r[7]
        polygon_md: dict[str, Any] = {}
        if polygon_md_raw:
            try:
                polygon_md = (
                    json.loads(polygon_md_raw)
                    if isinstance(polygon_md_raw, str)
                    else polygon_md_raw
                )
                if not isinstance(polygon_md, dict):
                    polygon_md = {}
            except Exception:
                polygon_md = {}
        art = {
            "id": r[0],
            "url": r[1],
            "source": r[2],
            # Defensive HTML strip — covers rows ingested before the
            # source-level strip shipped (and before the one-off backfill
            # runs) so the LA briefing never sees raw markup/entities.
            "headline": strip_html(r[3]),
            "body_excerpt": strip_html(r[4]) or None,
            "published_at": r[5],
            "related_symbols_hint": r[6],
            "polygon_metadata": polygon_md,
            "publisher_domain": r[8] if len(r) > 8 else None,
            # Phase 1 — Tier B3.c trafilatura output. NULL for legacy
            # rows; the render path prefers full_text over body_excerpt
            # when both are present.
            "full_text": strip_html(r[9]) or None if len(r) > 9 else None,
        }
        art = classify_article(art)
        if not include_pr_wires and art["credibility_tier"] == 4:
            continue
        out.append(art)
    return out


def get_market_news(
    *,
    lookback_days: int = 2,
    limit: int = 30,
    include_pr_wires: bool = False,
) -> list[dict[str, Any]]:
    """Recent MARKET-WIDE news (NOT symbol-scoped) — newest-first, classified,
    Tier-4 PR wires dropped, deduped by headline. For the daily brief's
    "top market news" pick, where the LLM selects the few stories most
    impactful to the broad market and analyzes them. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
            rows = conn.execute(
                text(
                    """
                    SELECT id, url, source, headline, body_excerpt,
                           published_at, related_symbols_hint, polygon_metadata,
                           publisher_domain, full_text
                    FROM news_articles_raw
                    WHERE published_at >= :since
                      AND LENGTH(headline) >= :min_hl
                    ORDER BY published_at DESC
                    LIMIT :lim
                    """
                ),
                {"since": since, "min_hl": _MIN_HEADLINE_LEN, "lim": int(limit) * 3},
            ).fetchall()
    except Exception as e:
        log.warning("get_market_news failed: %s", e)
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in rows:
        polygon_md_raw = r[7]
        polygon_md: dict[str, Any] = {}
        if polygon_md_raw:
            try:
                polygon_md = json.loads(polygon_md_raw) if isinstance(polygon_md_raw, str) else polygon_md_raw
                if not isinstance(polygon_md, dict):
                    polygon_md = {}
            except Exception:
                polygon_md = {}
        art = {
            "id": r[0], "url": r[1], "source": r[2],
            "headline": strip_html(r[3]),
            "body_excerpt": strip_html(r[4]) or None,
            "published_at": r[5],
            "related_symbols_hint": r[6],
            "polygon_metadata": polygon_md,
            "publisher_domain": r[8] if len(r) > 8 else None,
            "full_text": strip_html(r[9]) or None if len(r) > 9 else None,
        }
        art = classify_article(art)
        if not include_pr_wires and art["credibility_tier"] == 4:
            continue
        key = (art["headline"] or "").strip().lower()[:90]
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(art)
        if len(out) >= limit:
            break
    return out


def render_market_news_block(*, lookback_days: int = 2, limit: int = 18) -> str | None:
    """Plain-text pool of recent BROAD-MARKET headlines for the brief's
    'top market news' pick. Primary source is the macro/market wire (the
    Finnhub 'general' feed captured by geopolitics_engine — Fed, rates,
    indices, policy, geopolitics); supplemented by a few recent high-
    credibility ingested stories. Returns None when nothing on file."""
    lines: list[str] = []
    # Primary — the macro/market wire (genuinely market-moving headlines).
    try:
        from .geopolitics_engine import get_market_headlines
        for h in get_market_headlines(limit=limit):
            src = h.get("source") or "?"
            hl = (h.get("headline") or "").strip()
            if hl:
                lines.append(f"- {src}: {hl}")
    except Exception as e:
        log.debug("render_market_news_block: macro wire failed: %s", e)
    # Supplement — a few recent high-credibility ingested stories (breadth).
    try:
        for a in get_market_news(lookback_days=lookback_days, limit=6):
            src = a.get("source") or a.get("publisher_domain") or "?"
            hint = a.get("related_symbols_hint") or ""
            tickers = f" [{hint[:30]}]" if hint else ""
            lines.append(f"- {src}{tickers}: {a.get('headline')}")
    except Exception:
        pass
    if not lines:
        return None
    return ("## TOP MARKET NEWS (macro/market wire — pick the 3 MOST impactful to the "
            "broad stock market; skip lifestyle/clickbait)\n" + "\n".join(lines))


def _insight_for_symbol(article: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    """Pull the Polygon insight entry matching `symbol`, when present."""
    md = article.get("polygon_metadata") or {}
    insights = md.get("insights") if isinstance(md, dict) else None
    if not isinstance(insights, list):
        return None
    sym_u = (symbol or "").strip().upper()
    for ins in insights:
        if isinstance(ins, dict) and (ins.get("ticker") or "").upper() == sym_u:
            return ins
    return None


def _fmt_date(iso: str | None) -> str:
    if not iso:
        return "(no date)"
    try:
        d = (
            datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
            if "T" in str(iso)
            else datetime.fromisoformat(str(iso))
        )
        return d.strftime("%Y-%m-%d")
    except Exception:
        return str(iso)[:10]


def _shorten(text_str: str | None, n: int = 220) -> str:
    if not text_str:
        return ""
    s = " ".join(str(text_str).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def render_news_block(
    symbol: str,
    *,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
    top_n: int = _DEFAULT_TOP_N,
    include_pr_wires: bool = False,
) -> str | None:
    """Render the LA briefing's news block (plain text). Returns None
    when no news on file — the briefing template should `if block:`
    skip rather than show an empty header.

    Format:

      ## RECENT NEWS (last 90 days) — N articles
      Sentiment (Polygon insights, weighted by source tier): bull 12 / neutral 5 / bear 3
      Top sources by article count: Benzinga (T2) 14, Motley Fool (T3) 9

      1. 2026-05-15 · Benzinga [investment-grade]
         iPhone tariff exposure narrows after Section 232 ruling
         INSIGHT (positive): Apple's tariff exposure has materially declined…
      2. ...
    """
    articles = get_recent_news(
        symbol,
        lookback_days=lookback_days,
        include_pr_wires=include_pr_wires,
        limit=200,
    )
    if not articles:
        return None

    # ── Sentiment aggregation (weighted by source-tier credibility) ─
    sentiment_counts: dict[str, float] = {"positive": 0.0, "negative": 0.0, "neutral": 0.0}
    raw_sentiment_counts: Counter = Counter()
    sources_count: Counter = Counter()
    for a in articles:
        sources_count[a["source"]] += 1
        ins = _insight_for_symbol(a, symbol)
        if ins:
            s = (ins.get("sentiment") or "").lower()
            if s in sentiment_counts:
                w = float(a.get("credibility_weight") or 0.4)
                sentiment_counts[s] += w
                raw_sentiment_counts[s] += 1

    # ── Pick top N for the narrative block ─────────────────────────
    # Sort by (credibility_weight DESC, published_at DESC). Surface
    # higher-tier articles first; ties broken by recency.
    def _sort_key(a: dict[str, Any]) -> tuple:
        return (-(a.get("credibility_weight") or 0.0), a.get("published_at") or "")

    picked = sorted(articles, key=_sort_key)[:top_n]
    # Within the picked set, render newest-first so the LA sees the
    # most recent narrative first.
    picked.sort(key=lambda a: a.get("published_at") or "", reverse=True)

    # ── Build the text block ───────────────────────────────────────
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines: list[str] = []
    lines.append(
        f"### RECENT NEWS (last {lookback_days} days, today {today}) — "
        f"{len(articles)} articles"
    )
    # Sentiment (only render when we have any insights)
    insight_total = int(sum(raw_sentiment_counts.values()))
    if insight_total > 0:
        lines.append(
            f"Sentiment (Polygon insights, n={insight_total}, weighted by source tier): "
            f"bull {sentiment_counts['positive']:.1f} / "
            f"neutral {sentiment_counts['neutral']:.1f} / "
            f"bear {sentiment_counts['negative']:.1f}"
        )
    # Top sources
    top_srcs = sources_count.most_common(5)
    if top_srcs:
        src_strs: list[str] = []
        for src, n in top_srcs:
            tier = classify_article({"source": src})["credibility_tier"]
            src_strs.append(f"{src} (T{tier}) {n}")
        lines.append(f"Top sources: {', '.join(src_strs)}")
    lines.append("")
    # Top N narrative
    for i, a in enumerate(picked, start=1):
        date_s = _fmt_date(a.get("published_at"))
        src = a.get("source") or "?"
        tier_label = a.get("credibility_label") or "unknown"
        lines.append(f"{i}. {date_s} · {src} [{tier_label}]")
        lines.append(f"   {_shorten(a.get('headline'), 200)}")
        ins = _insight_for_symbol(a, symbol)
        if ins:
            sent = (ins.get("sentiment") or "neutral").upper()
            reason = _shorten(ins.get("sentiment_reasoning"), 220)
            if reason:
                lines.append(f"   INSIGHT ({sent}): {reason}")
            else:
                lines.append(f"   INSIGHT ({sent})")
        # B3.c Phase 0 — surface body_excerpt / full_text for higher-tier
        # articles so the LA reads the actual reporting, not just the
        # headline + Polygon insight. Gate on credibility_tier <= 2 so
        # Motley Fool / Benzinga / PR wires don't bloat the block. Prefer
        # full_text (Phase 1 trafilatura output) over body_excerpt when
        # both present. Cap at 1200 chars per article; ~6 articles ×
        # 1200ch ≈ 7 KB extra context (~1.5 K Opus tokens).
        tier = a.get("credibility_tier", 4)
        if tier <= 2:
            body = (a.get("full_text") or a.get("body_excerpt") or "").strip()
            if body and len(body) >= 200:
                lines.append(f"   BODY: {_shorten(body, 1200)}")
    lines.append("")
    # Closing guidance — same temporal-anchor + staleness discipline as
    # the LA's other tool results (D1 carries the same `today` framing).
    lines.append(
        "Treat these as evolving context layered on top of the most recent 10-K/10-Q. "
        "Where a news item materially supersedes a stale filing-extracted risk or "
        "opportunity (e.g. tariff regime change, regulatory ruling, M&A close), "
        "downweight the filing item and reflect the news in scenario probabilities. "
        "PR-wire sources are excluded by default; remaining items have been credibility-"
        "weighted (T1 investment-grade > T2 semi-pro > T3 retail/opinion)."
    )
    return "\n".join(lines)


# Policy/regulatory event types from the news classifier that matter for the
# thesis but are NOT covered by the FDA/gov-award/patent regulatory engine —
# this is how export controls, antitrust, tariffs and geopolitics reach the LA
# for names like NVDA/AAPL.
_POLICY_EVENT_TYPES = ("regulatory_action", "geopolitical", "macro_pivot", "litigation")


def render_regulatory_news_block(symbol: str, *, lookback_days: int = 120, limit: int = 6) -> str:
    """Render a `### REGULATORY & POLICY` block from classified news_events
    (regulatory_action / geopolitical / macro_pivot / litigation) affecting the
    symbol, each with its real article source URL. Returns "" when none.
    Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return ""
    try:
        eng = get_engine()
        since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT e.event_type, e.severity, e.horizon_impact_days,
                           e.rationale, e.is_material, e.affected_symbols,
                           a.headline, a.url, a.source, a.published_at
                    FROM news_events e
                    JOIN news_articles_raw a ON a.id = e.article_id
                    WHERE a.published_at >= :since
                      AND e.event_type IN ('regulatory_action','geopolitical','macro_pivot','litigation')
                      AND e.affected_symbols LIKE :pat
                    ORDER BY a.published_at DESC
                    LIMIT :lim
                    """
                ),
                {"since": since, "pat": f"%{sym}%", "lim": int(limit) * 2},
            ).fetchall()
    except Exception as e:
        log.debug("render_regulatory_news_block(%s) failed: %s", sym, e)
        return ""

    picked = [r for r in rows if bool(r[4])][: int(limit)] or list(rows)[: int(limit)]
    if not picked:
        return ""

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines: list[str] = [
        f"### REGULATORY & POLICY (news-derived, last {lookback_days} days, today {today})",
        "Export-control / antitrust / tariff / litigation events the FDA-style "
        "regulatory engine does not capture. Independent media; cite by the article link.",
    ]
    for r in picked:
        etype = str(r[0] or "").replace("_", " ")
        sev = str(r[1] or "").strip()
        headline = _shorten(strip_html(r[6]), 140)
        src = r[8] or "news"
        date = _fmt_date(r[9])
        sev_tag = f" · {sev}" if sev else ""
        line = f"- [{etype}{sev_tag}] {headline} ({src}, {date})"
        if r[7]:
            line += f" — {r[7]}"
        lines.append(line)
    return "\n".join(lines)


def summarize_news(
    symbol: str,
    *,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
) -> dict[str, Any] | None:
    """Structured summary for non-briefing consumers (analyst_tools, chat).
    Returns None when no news on file."""
    articles = get_recent_news(symbol, lookback_days=lookback_days, include_pr_wires=False)
    if not articles:
        return None
    counts = Counter()
    sentiment = {"positive": 0, "neutral": 0, "negative": 0}
    for a in articles:
        counts[a["source"]] += 1
        ins = _insight_for_symbol(a, symbol)
        if ins:
            s = (ins.get("sentiment") or "").lower()
            if s in sentiment:
                sentiment[s] += 1
    return {
        "symbol": symbol.upper(),
        "lookback_days": lookback_days,
        "total_articles": len(articles),
        "sentiment_counts": sentiment,
        "top_sources": counts.most_common(8),
    }
