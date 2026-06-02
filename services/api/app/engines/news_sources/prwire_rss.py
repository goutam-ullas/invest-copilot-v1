"""PR Newswire / Business Wire / GlobeNewswire combined RSS reader (Phase A).

Each wire publishes a free RSS feed of all releases. We poll the master
news-release lists and parse ticker mentions out of the body via the
SEC-style format `(NYSE: ABC)` / `(NASDAQ: XYZ)` so Phase B has the
related symbols pre-extracted.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from ._textutil import strip_html

log = logging.getLogger(__name__)

_FEEDS = [
    ("prnewswire", "https://www.prnewswire.com/rss/news-releases-list.rss"),
    ("businesswire", "https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeGVtRVw=="),
    ("globenewswire", "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies"),
]

_BODY_EXCERPT_CHARS = 2000
_TICKER_RE = re.compile(
    r"\((?:NYSE|NASDAQ|AMEX|NYSEAMERICAN|NYSE\s*Arca|OTC|OTCMKTS|TSX|CBOE)\s*:\s*([A-Z][A-Z0-9.\-]{0,9})\)",
    re.IGNORECASE,
)


def fetch_prwire(
    *,
    since: datetime | None = None,
    feedparser_module: Any | None = None,
    feeds: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Fetch combined PR-wire RSS feeds.

    Returns:
        {"ok": True, "rows": [...], "feed_errors": {feed_name: reason}}
        {"ok": False, "reason": str, "rows": []} only on import errors.
    Never raises.
    """
    try:
        if feedparser_module is None:
            import feedparser as feedparser_module  # type: ignore
    except Exception as e:
        log.warning("prwire_rss: feedparser import failed: %s", e)
        return {"ok": False, "reason": f"feedparser_import_error:{e}", "rows": []}

    use_feeds = feeds if feeds is not None else _FEEDS
    cutoff_ts = _to_utc_epoch(since) if since else None

    rows: list[dict[str, Any]] = []
    feed_errors: dict[str, str] = {}

    for feed_name, feed_url in use_feeds:
        try:
            parsed = feedparser_module.parse(feed_url)
        except Exception as e:
            log.warning("prwire_rss: %s parse failed: %s", feed_name, e)
            feed_errors[feed_name] = f"parse_error:{e}"
            continue

        entries = getattr(parsed, "entries", None) or []
        for entry in entries:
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
    # GlobeNewswire / PR Newswire bodies arrive as `<p>…</p>` HTML. Strip
    # before storing and before ticker extraction so the (NYSE: ABC)
    # regex runs against clean text.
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
    """Pull NYSE/NASDAQ-style ticker mentions from a body. Deduped, ordered."""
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
