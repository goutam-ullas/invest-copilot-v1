"""GDELT 2.1 DOC API client (Phase A news ingestion).

Free public endpoint:
    https://api.gdeltproject.org/api/v2/doc/doc

Returns JSON when `format=json` is set. We query for English-language
US-relevant business + geopolitical articles in a recent window.

Key fields used:
    title, url, seendate, excerpt, domain

The `domain` field is the canonical T1-credibility signal — GDELT
indexes reuters.com, bloomberg.com, apnews.com, wsj.com, ft.com,
cnbc.com, etc. directly. We carry it through into `publisher_domain`
so `publisher_credibility.classify_article` can route the article into
Tier 1 rather than the catch-all Tier 0 it was getting before
2026-05-21.

Two entry points:
  fetch_gdelt() — general business news ingest (legacy default)
  fetch_gdelt_for_symbol() — per-symbol fanout against the T1 domain
    whitelist; used by the news_summarizer / D6 V2 supersession path
    to backfill investment-grade coverage when needed.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import requests

from ._textutil import strip_html

log = logging.getLogger(__name__)

_BASE_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
# Default query: English-language financial / business / geopolitics.
_DEFAULT_QUERY = (
    '(stocks OR earnings OR "Federal Reserve" OR tariffs OR sanctions '
    'OR acquisition OR IPO OR "interest rates" OR inflation) '
    "sourcelang:eng"
)
_BODY_EXCERPT_CHARS = 2000
_MAX_RECORDS = 250

# Investment-grade domain whitelist for per-symbol fanout. Mirrors
# publisher_credibility.TIER_1 (kept inline so this module stays
# self-contained — change both lists together).
T1_DOMAINS: tuple[str, ...] = (
    "reuters.com",
    "bloomberg.com",
    "apnews.com",
    "wsj.com",
    "ft.com",
    "nytimes.com",
    "cnbc.com",
    "marketwatch.com",
    "economist.com",
    "nasdaq.com",
)


def fetch_gdelt(
    *,
    since: datetime | None = None,
    query: str | None = None,
    max_records: int = _MAX_RECORDS,
    requests_module: Any | None = None,
) -> dict[str, Any]:
    """Fetch recent GDELT articles. Default window = 24h prior to now.

    Returns:
        {"ok": True, "rows": [...], "fetched": int}
        {"ok": False, "reason": str, "rows": []}
    Never raises.
    """
    rq = requests_module or requests

    cutoff = since or (datetime.now(tz=timezone.utc) - timedelta(hours=24))
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)

    timespan = _build_timespan(cutoff)
    params = {
        "query": query or _DEFAULT_QUERY,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": max(1, min(int(max_records), _MAX_RECORDS)),
        "timespan": timespan,
        "sort": "DateDesc",
    }

    try:
        r = rq.get(_BASE_URL, params=params, timeout=15)
    except Exception as e:
        log.warning("gdelt_client: HTTP error: %s", e)
        return {"ok": False, "reason": f"http_error:{e}", "rows": []}

    status = getattr(r, "status_code", 0)
    if status >= 400:
        log.warning("gdelt_client: bad status %s", status)
        return {"ok": False, "reason": f"status_{status}", "rows": []}

    try:
        data = r.json()
    except Exception as e:
        log.warning("gdelt_client: json parse failed: %s", e)
        return {"ok": False, "reason": f"json_parse:{e}", "rows": []}

    articles = data.get("articles") if isinstance(data, dict) else None
    if not isinstance(articles, list):
        return {"ok": True, "rows": [], "fetched": 0}

    rows: list[dict[str, Any]] = []
    for art in articles:
        if not isinstance(art, dict):
            continue
        row = _row_from_article(art)
        if row is None:
            continue
        rows.append(row)

    return {"ok": True, "rows": rows, "fetched": len(rows)}


def fetch_gdelt_for_symbol(
    symbol: str,
    *,
    company_name: str | None = None,
    aliases: list[str] | None = None,
    since: datetime | None = None,
    domains: tuple[str, ...] = T1_DOMAINS,
    max_records: int = _MAX_RECORDS,
    requests_module: Any | None = None,
) -> dict[str, Any]:
    """Per-symbol GDELT fanout against the T1 domain whitelist.

    Builds a GDELT query like:
        ("Apple Inc" OR "AAPL") (domain:reuters.com OR domain:bloomberg.com OR ...)

    The result carries `related_symbols_hint=SYMBOL` so the downstream
    classifier maps each article to the symbol without a fanout pass.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "reason": "no_symbol", "rows": []}

    name_terms = [sym]
    if company_name:
        name_terms.append(f'"{company_name.strip()}"')
    for alias in aliases or []:
        if alias and alias.strip():
            name_terms.append(f'"{alias.strip()}"')
    name_clause = "(" + " OR ".join(name_terms) + ")"

    domain_clause = "(" + " OR ".join(f"domain:{d}" for d in domains) + ")"
    query = f"{name_clause} {domain_clause} sourcelang:eng"

    # Use a longer default window for per-symbol queries — supersession
    # classification needs ~90 days of context, but GDELT returns max 250
    # per call so we may need pagination for very active symbols. Default
    # to 90d since most calls won't saturate.
    since = since or (datetime.now(tz=timezone.utc) - timedelta(days=90))
    result = fetch_gdelt(
        since=since, query=query,
        max_records=max_records, requests_module=requests_module,
    )
    if result.get("ok"):
        for row in result.get("rows") or []:
            row["related_symbols_hint"] = sym
    return result


def _build_timespan(cutoff: datetime) -> str:
    """GDELT accepts timespan like `24h`, `7d`. Convert seconds-since-cutoff."""
    delta = datetime.now(tz=timezone.utc) - cutoff
    minutes = max(15, int(delta.total_seconds() // 60))
    if minutes >= 1440:
        return f"{minutes // 1440}d"
    if minutes >= 60:
        return f"{minutes // 60}h"
    return f"{minutes}min"


def _row_from_article(art: dict[str, Any]) -> dict[str, Any] | None:
    url = art.get("url") or art.get("documentidentifier")
    title = art.get("title") or art.get("Title")
    if not url or not title:
        return None
    seendate = art.get("seendate") or art.get("dateadded")
    domain = _domain_for(art, url)
    # GDELT titles/excerpts are usually clean, but strip defensively so
    # any stray markup/entities never reach storage or LLM context.
    headline = strip_html(title)
    if not headline:
        return None
    return {
        "url": str(url).strip(),
        "source": "gdelt",
        "publisher_domain": domain,
        "headline": headline,
        "body_excerpt": (strip_html(art.get("excerpt"))[:_BODY_EXCERPT_CHARS]) or None,
        "published_at": _gdelt_date_iso(seendate),
        "related_symbols_hint": None,
    }


def _domain_for(art: dict[str, Any], url: str) -> str | None:
    """Prefer GDELT's `domain` field; fall back to urlparse(url).netloc."""
    raw = art.get("domain") or art.get("Domain")
    if raw:
        return str(raw).strip().lower().lstrip("www.")
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host or None
    except Exception:
        return None


def _gdelt_date_iso(raw: Any) -> str:
    """GDELT returns dates like 20260420T103000Z. Convert to ISO 8601."""
    if not raw:
        return datetime.now(tz=timezone.utc).isoformat()
    s = str(raw).strip()
    try:
        if "T" in s and len(s) >= 15:
            # 20260420T103000Z
            dt = datetime.strptime(s[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
            return dt.isoformat()
        if len(s) == 14 and s.isdigit():
            dt = datetime.strptime(s, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            return dt.isoformat()
    except Exception:
        pass
    return s
