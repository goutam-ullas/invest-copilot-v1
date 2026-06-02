"""Specialist trade-publication RSS reader (B1.b — News pipeline upgrade).

Adds a curated set of sector-specific publications to the news pipeline.
These feeds have an order-of-magnitude higher signal density per article
than the GDELT firehose for sector-specific catalysts (drug pipelines,
regulatory rulings, healthcare M&A, tech rumors). Mirrors the prwire_rss
pattern: one feed-list registry, per-feed graceful failure, returns flat
rows ready for downstream ingestion.

Selection criteria:
  - Free RSS or low-friction RSS that doesn't require login.
  - Active publication (more than weekly cadence).
  - Investment-grade reporting standards in its vertical.

Selection deliberately skips paid-tier feeds (The Information, Politico Pro)
because we can't validate them without a subscription. Add via env var
NEWS_INGESTION_SPECIALIST_EXTRA_FEEDS (comma-separated `name|url` pairs)
without touching this list.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any

from ._textutil import strip_html

log = logging.getLogger(__name__)

_BODY_EXCERPT_CHARS = 2000

# Reuses the prwire ticker pattern (NYSE/NASDAQ-style mentions) so any
# explicit ticker callouts in specialist body text get pre-extracted.
_TICKER_RE = re.compile(
    r"\((?:NYSE|NASDAQ|AMEX|NYSEAMERICAN|NYSE\s*Arca|OTC|OTCMKTS|TSX|CBOE)"
    r"\s*:\s*([A-Z][A-Z0-9.\-]{0,9})\)",
    re.IGNORECASE,
)

# Curated feed registry. Each tuple: (publisher_name, feed_url).
# Publisher names match downstream publisher_credibility tier mapping
# (TIER_SPECIALIST below promotes the relevant subset).
_FEEDS: list[tuple[str, str]] = [
    # Biotech / pharma — Endpoints News and Stat News are the gold-standard
    # specialist publications. Both publish 10-20 newsworthy pieces per day.
    ("endpoints_news", "https://endpts.com/feed/"),
    ("stat_news", "https://www.statnews.com/feed/"),
    ("fierce_biotech", "https://www.fiercebiotech.com/rss/xml"),
    ("fierce_pharma", "https://www.fiercepharma.com/rss/xml"),
    # Healthcare (devices, payers, systems)
    ("modern_healthcare", "https://www.modernhealthcare.com/feed"),
    # Energy / commodities — RSS for the underlying analytical commentary.
    # Headlines are free even when the deep dives are paywalled.
    ("oil_price", "https://oilprice.com/rss/main"),
    # Banking / financials
    ("american_banker", "https://www.americanbanker.com/feed"),
    # Reuters health/business agency feeds (free RSS surfaced via the
    # agency.reuters.com path; deeper articles are syndicated by Tier 1
    # consumers but the RSS hits earlier).
    ("reuters_health", "https://www.reuters.com/arc/outboundfeeds/rss/category/healthcare/"),
    ("reuters_business", "https://www.reuters.com/arc/outboundfeeds/rss/category/business/"),
]


def _resolve_feeds() -> list[tuple[str, str]]:
    """Default registry + optional env-var extensions."""
    out = list(_FEEDS)
    extra = os.getenv("NEWS_INGESTION_SPECIALIST_EXTRA_FEEDS") or ""
    for raw in extra.split(","):
        raw = raw.strip()
        if not raw or "|" not in raw:
            continue
        name, url = raw.split("|", 1)
        name = name.strip()
        url = url.strip()
        if name and url:
            out.append((name, url))
    return out


def fetch_specialist(
    *,
    since: datetime | None = None,
    feedparser_module: Any | None = None,
    feeds: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Fetch the curated specialist trade-pub RSS feeds.

    Returns:
        {"ok": True, "rows": [...], "feed_errors": {feed_name: reason}}
        {"ok": False, "reason": str, "rows": []} only on import errors.
    Never raises.
    """
    try:
        if feedparser_module is None:
            import feedparser as feedparser_module  # type: ignore
    except Exception as e:
        log.warning("specialist_rss: feedparser import failed: %s", e)
        return {"ok": False, "reason": f"feedparser_import_error:{e}", "rows": []}

    use_feeds = feeds if feeds is not None else _resolve_feeds()
    cutoff_ts = _to_utc_epoch(since) if since else None

    rows: list[dict[str, Any]] = []
    feed_errors: dict[str, str] = {}

    for feed_name, feed_url in use_feeds:
        try:
            parsed = feedparser_module.parse(feed_url)
        except Exception as e:
            log.warning("specialist_rss: %s parse failed: %s", feed_name, e)
            feed_errors[feed_name] = f"parse_error:{e}"
            continue

        entries = getattr(parsed, "entries", None) or []
        for entry in entries[:50]:  # cap per-feed to keep ingestion bounded
            row = _row_from_entry(entry, feed_name)
            if row is None:
                continue
            if cutoff_ts is not None and _published_epoch(row) < cutoff_ts:
                continue
            rows.append(row)

    return {"ok": True, "rows": rows, "feed_errors": feed_errors}


def _row_from_entry(entry: Any, feed_name: str) -> dict[str, Any] | None:
    title = _attr(entry, "title")
    link = _attr(entry, "link")
    if not title or not link:
        return None
    # Strip HTML/entities from title + body before storing and before
    # ticker extraction.
    title = strip_html(title)
    if not title:
        return None
    summary = (
        _attr(entry, "summary")
        or _attr(entry, "description")
        or _attr(entry, "subtitle")
        or ""
    )
    summary = strip_html(summary)
    excerpt = summary[:_BODY_EXCERPT_CHARS] if summary else None
    tickers = _extract_tickers(f"{title}\n{summary}")
    return {
        "url": link,
        "source": feed_name,
        "headline": title,
        "body_excerpt": excerpt,
        "published_at": _entry_published_iso(entry),
        "related_symbols_hint": ",".join(tickers) if tickers else None,
    }


def _extract_tickers(text: str) -> list[str]:
    if not text:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for match in _TICKER_RE.finditer(text):
        sym = (match.group(1) or "").upper().strip()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        out.append(sym)
    return out


def _attr(entry: Any, key: str) -> str | None:
    val = entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)
    if val is None:
        return None
    return str(val).strip() or None


def _entry_published_iso(entry: Any) -> str:
    parsed = None
    if isinstance(entry, dict):
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        published = entry.get("published") or entry.get("updated")
    else:
        parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
        published = getattr(entry, "published", None) or getattr(entry, "updated", None)

    if parsed is not None:
        try:
            dt = datetime(*parsed[:6], tzinfo=timezone.utc)
            return dt.isoformat()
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
