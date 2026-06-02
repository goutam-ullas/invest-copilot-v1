"""Google News RSS per-symbol fetcher with `site:` filter to target
Tier-1 publishers (reuters.com / bloomberg.com / apnews.com / wsj.com /
ft.com / cnbc.com).

Closes the T1-news-coverage gap left by Polygon (which carries mostly
T2/T3/T4 outlets) and GDELT (which we now also use, but Google News'
search-engine ranking surfaces different articles than GDELT's bulk
crawl). The two together produce a more complete T1 corpus than either
alone.

Google's RSS endpoint accepts standard search syntax:

    https://news.google.com/rss/search?q=%22AAPL%22+site%3Areuters.com&hl=en-US&gl=US&ceid=US%3Aen

The `site:` operator restricts results to the specified domain. We
fanout one request per (symbol × T1 domain) — keeps the query simple
and the publisher_domain unambiguous (the domain we asked for is the
domain we got).

Cost: free. Rate limit: undocumented but Google has historically allowed
modest polling (we keep this to active_coverage on a daily cadence to
stay well under any threshold).

Returns flat rows shaped like the other news_sources modules:
    {url, source='google_news', publisher_domain, headline, body_excerpt,
     published_at, related_symbols_hint=symbol}
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

from ._textutil import strip_html

log = logging.getLogger(__name__)

_BASE_URL = "https://news.google.com/rss/search"
_BODY_EXCERPT_CHARS = 2000

# Default per-symbol T1 fanout list. Same set as
# publisher_credibility.DOMAIN_TIER_MAP Tier 1, ordered by signal
# density for our use case (Reuters first — best dated supersession
# coverage for regulatory / trade / M&A).
DEFAULT_T1_DOMAINS: tuple[str, ...] = (
    "reuters.com",
    "bloomberg.com",
    "apnews.com",
    "wsj.com",
    "ft.com",
    "cnbc.com",
    "nytimes.com",
    "marketwatch.com",
)


def fetch_google_news_for_symbol(
    symbol: str,
    *,
    company_name: str | None = None,
    domains: tuple[str, ...] = DEFAULT_T1_DOMAINS,
    since: datetime | None = None,
    feedparser_module: Any | None = None,
    max_per_domain: int = 30,
) -> dict[str, Any]:
    """Fetch one Google News RSS feed per (symbol × domain). Returns
    a flat row list across all domains.

    Args:
        symbol: ticker, e.g. 'AAPL'
        company_name: optional human-readable name to broaden the query
            (e.g. 'Apple Inc' — picks up coverage that uses only the
            company name not the ticker)
        domains: T1 domain whitelist to fanout against
        since: optional cutoff — articles older than this dropped
        max_per_domain: hard cap on rows per (symbol, domain) call

    Returns:
        {"ok": True, "rows": [...], "fetched_per_domain": {...}}
    Never raises.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "reason": "no_symbol", "rows": []}

    try:
        if feedparser_module is None:
            import feedparser as feedparser_module  # type: ignore
    except Exception as e:
        log.warning("google_news_rss: feedparser import failed: %s", e)
        return {"ok": False, "reason": f"feedparser_import_error:{e}", "rows": []}

    cutoff_ts = _to_utc_epoch(since) if since else None

    # Build the term clause. Prefer ticker AND name when both available
    # for higher precision; ticker alone otherwise.
    if company_name and company_name.strip():
        term = f'("{sym}" OR "{company_name.strip()}")'
    else:
        term = f'"{sym}"'

    rows: list[dict[str, Any]] = []
    per_domain: dict[str, int] = {}
    for d in domains:
        q = f"{term} site:{d}"
        url = (
            f"{_BASE_URL}?q={quote_plus(q)}"
            "&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            parsed = feedparser_module.parse(url)
        except Exception as e:
            log.warning("google_news_rss: parse failed for %s @ %s: %s", sym, d, e)
            per_domain[d] = 0
            continue

        entries = getattr(parsed, "entries", None) or []
        kept = 0
        for entry in entries[:max_per_domain]:
            row = _row_from_entry(entry, sym, d)
            if row is None:
                continue
            if cutoff_ts is not None and _published_epoch(row) < cutoff_ts:
                continue
            rows.append(row)
            kept += 1
        per_domain[d] = kept

    return {"ok": True, "rows": rows, "fetched_per_domain": per_domain}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _row_from_entry(entry: Any, symbol: str, domain: str) -> dict[str, Any] | None:
    title = _attr(entry, "title")
    link = _attr(entry, "link")
    if not title or not link:
        return None
    # Google News RSS titles/descriptions arrive as raw HTML (the summary
    # is an `<a href="…">…</a>` block). Strip before storing so the DB and
    # downstream LLM context hold clean text.
    title = strip_html(title)
    if not title:
        return None
    summary = _attr(entry, "summary") or _attr(entry, "description") or ""
    summary = strip_html(summary)
    if summary:
        summary = summary[:_BODY_EXCERPT_CHARS]
    published_at = _entry_published_iso(entry)
    return {
        "url": link,
        "source": "google_news",
        "publisher_domain": domain,
        "headline": title,
        "body_excerpt": summary or None,
        "published_at": published_at,
        "related_symbols_hint": symbol,
    }


def _attr(entry: Any, key: str) -> str | None:
    val = None
    if isinstance(entry, dict):
        val = entry.get(key)
    else:
        val = getattr(entry, key, None)
    if val is None:
        return None
    return str(val).strip() or None


def _entry_published_iso(entry: Any) -> str:
    parsed = None
    if isinstance(entry, dict):
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        published = entry.get("published") or entry.get("updated")
    else:
        parsed = getattr(entry, "published_parsed", None) or getattr(
            entry, "updated_parsed", None
        )
        published = getattr(entry, "published", None) or getattr(entry, "updated", None)
    if parsed is not None:
        try:
            return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat()
        except Exception:
            pass
    if published:
        return str(published)
    return datetime.now(tz=timezone.utc).isoformat()


def _to_utc_epoch(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _published_epoch(row: dict[str, Any]) -> float:
    raw = row.get("published_at")
    if not raw:
        return 0.0
    try:
        s = str(raw).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0
