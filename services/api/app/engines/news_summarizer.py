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
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .publisher_credibility import (
    classify_article,
    label_for_tier,
)

log = logging.getLogger(__name__)

_DEFAULT_LOOKBACK_DAYS = 90
_DEFAULT_TOP_N = 6  # top N articles surfaced in narrative block
_MIN_HEADLINE_LEN = 15  # filter out feed garbage


def get_recent_news(
    symbol: str,
    *,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
    include_pr_wires: bool = False,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Pull recent news articles for a symbol.

    Filters:
      - `published_at` within lookback window
      - `related_symbols_hint` contains the symbol (substring match,
        works for both array stringifications and comma-joined formats)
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
                           publisher_domain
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
            "headline": r[3],
            "body_excerpt": r[4],
            "published_at": r[5],
            "related_symbols_hint": r[6],
            "polygon_metadata": polygon_md,
            "publisher_domain": r[8] if len(r) > 8 else None,
        }
        art = classify_article(art)
        if not include_pr_wires and art["credibility_tier"] == 4:
            continue
        out.append(art)
    return out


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
