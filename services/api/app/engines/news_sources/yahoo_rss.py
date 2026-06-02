"""Yahoo Finance per-symbol RSS fetcher (Phase A news ingestion).

Yahoo offers a free public RSS feed per ticker:
    https://feeds.finance.yahoo.com/rss/2.0/headline?s=<TICKER>&region=US&lang=en-US

Each item carries a title, link, summary, and published date. We attach
the symbol as `related_symbols_hint` so Phase B's classifier doesn't
have to re-derive it.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from ._textutil import strip_html

log = logging.getLogger(__name__)

_FEED_URL = (
    "https://feeds.finance.yahoo.com/rss/2.0/headline"
    "?s={symbol}&region=US&lang=en-US"
)
_BODY_EXCERPT_CHARS = 2000


def fetch_yahoo_rss(
    symbols: list[str],
    *,
    since: datetime | None = None,
    feedparser_module: Any | None = None,
) -> dict[str, Any]:
    """Fetch the Yahoo RSS feed for each symbol; return a flat row list.

    Args:
        symbols: tickers to poll. Empty list returns ok=True with no rows.
        since: optional cutoff — articles older than this are dropped.
        feedparser_module: dependency injection for tests.

    Returns:
        {"ok": True, "rows": [...], "symbol_errors": {sym: reason}}
        on success (even with partial per-symbol failures);
        {"ok": False, "reason": str, "rows": []} only on import failures.
    Never raises.
    """
    if not symbols:
        return {"ok": True, "rows": [], "symbol_errors": {}}

    try:
        if feedparser_module is None:
            import feedparser as feedparser_module  # type: ignore
    except Exception as e:
        log.warning("yahoo_rss: feedparser import failed: %s", e)
        return {"ok": False, "reason": f"feedparser_import_error:{e}", "rows": []}

    rows: list[dict[str, Any]] = []
    sym_errors: dict[str, str] = {}
    cutoff_ts = _to_utc_epoch(since) if since else None

    for raw_sym in symbols:
        sym = (raw_sym or "").strip().upper()
        if not sym:
            continue
        url = _FEED_URL.format(symbol=sym)
        try:
            parsed = feedparser_module.parse(url)
        except Exception as e:
            log.warning("yahoo_rss: parse failed for %s: %s", sym, e)
            sym_errors[sym] = f"parse_error:{e}"
            continue

        entries = getattr(parsed, "entries", None) or []
        for entry in entries:
            row = _row_from_entry(entry, sym)
            if row is None:
                continue
            if cutoff_ts is not None and _published_epoch(row) < cutoff_ts:
                continue
            rows.append(row)

    return {"ok": True, "rows": rows, "symbol_errors": sym_errors}


def _row_from_entry(entry: Any, symbol: str) -> dict[str, Any] | None:
    title = _attr(entry, "title")
    link = _attr(entry, "link")
    if not title or not link:
        return None
    # Strip any HTML/entities from feed title + summary before storing.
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
        "source": "yahoo",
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
    # feedparser sometimes exposes `published_parsed` as a struct_time.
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
