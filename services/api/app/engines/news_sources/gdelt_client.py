"""GDELT 2.1 DOC API client (Phase A news ingestion).

Free public endpoint:
    https://api.gdeltproject.org/api/v2/doc/doc

Returns JSON when `format=json` is set. We query for English-language
US-relevant business + geopolitical articles in a recent window.
GDELT does not return symbol metadata, so `related_symbols_hint` is
left blank — Phase B's classifier will do the per-symbol fanout.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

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
    return {
        "url": str(url).strip(),
        "source": "gdelt",
        "headline": str(title).strip(),
        "body_excerpt": (str(art.get("excerpt") or "")[:_BODY_EXCERPT_CHARS]) or None,
        "published_at": _gdelt_date_iso(seendate),
        "related_symbols_hint": None,
    }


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
