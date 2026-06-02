"""Polygon News API wrapper (Phase A news ingestion).

Reuses the existing Polygon credentials in `app/integrations/polygon.py`
(`settings.POLYGON_API_KEY`). The `/v2/reference/news` endpoint already
returns articles with ticker tags; we normalize them into the common
news-row shape.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from ...core.config import settings
from ._textutil import strip_html

log = logging.getLogger(__name__)

_BODY_EXCERPT_CHARS = 2000
_DEFAULT_LIMIT = 100


def fetch_polygon_news(
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    symbols: list[str] | None = None,
    limit: int = _DEFAULT_LIMIT,
    fetch_fn: Any | None = None,
) -> dict[str, Any]:
    """Fetch recent Polygon news articles.

    When `symbols` is supplied, queries per-ticker (the endpoint requires
    a ticker filter to be useful for batch ingestion). When omitted,
    queries the un-filtered firehose for the recent window — useful for
    catching macro news that doesn't carry a ticker tag.

    Args:
        since: oldest published_utc to keep. Default = 24h before now.
        symbols: optional ticker filter.
        limit: per-request cap.
        fetch_fn: dependency injection for tests; when None, uses the
            existing polygon._fetch_json wrapper (rate-limited + retried).

    Returns:
        {"ok": True, "rows": [...], "fetched": int}
        {"ok": False, "reason": str, "rows": []} on missing API key only.
    Never raises.
    """
    api_key = (settings.POLYGON_API_KEY or "").strip()
    if not api_key and fetch_fn is None:
        return {"ok": False, "reason": "polygon_api_key_missing", "rows": []}

    if fetch_fn is None:
        from ...integrations.polygon import _fetch_json as fetch_fn  # type: ignore

    cutoff = since or (datetime.now(tz=timezone.utc) - timedelta(hours=24))
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    since_iso = cutoff.date().isoformat()
    # Optional upper bound — enables bounded historical windows for backfill.
    until_iso = None
    if until is not None:
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        until_iso = until.date().isoformat()

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _base(extra: dict) -> dict:
        p = {
            "limit": max(1, int(limit)),
            "sort": "published_utc",
            "order": "desc",
            "published_utc.gte": since_iso,
        }
        if until_iso:
            p["published_utc.lte"] = until_iso
        p.update(extra)
        return p

    queries: list[dict[str, Any]] = []
    if symbols:
        for raw_sym in symbols:
            sym = (raw_sym or "").strip().upper()
            if not sym:
                continue
            queries.append(_base({"ticker": sym}))
    else:
        queries.append(_base({}))

    for params in queries:
        try:
            data = fetch_fn("/v2/reference/news", params)
        except Exception as e:
            log.warning("polygon_news: fetch_json error: %s", e)
            continue
        if not isinstance(data, dict):
            continue
        results = data.get("results")
        if not isinstance(results, list):
            continue
        for art in results:
            if not isinstance(art, dict):
                continue
            row = _row_from_article(art)
            if row is None:
                continue
            dedupe_id = str(art.get("id") or row["url"])
            if dedupe_id in seen_ids:
                continue
            seen_ids.add(dedupe_id)
            rows.append(row)

    return {"ok": True, "rows": rows, "fetched": len(rows)}


def _row_from_article(art: dict[str, Any]) -> dict[str, Any] | None:
    url = art.get("article_url") or art.get("amp_url") or art.get("url")
    title = art.get("title")
    if not url or not title:
        return None
    # Polygon's title/description are normally plain text, but strip
    # defensively for consistency with the RSS sources.
    headline = strip_html(title)
    if not headline:
        return None
    description = strip_html(art.get("description"))
    excerpt = description[:_BODY_EXCERPT_CHARS] if description else None
    tickers = art.get("tickers")
    hint: str | None = None
    if isinstance(tickers, list) and tickers:
        clean = [str(t).strip().upper() for t in tickers if t]
        clean = [t for t in clean if t]
        if clean:
            hint = ",".join(clean)

    # D7.a (2026-05-20) — Capture Polygon's rich metadata:
    # - publisher.name lifted into `source` so downstream sees the
    #   actual outlet (Reuters / Benzinga / Motley Fool / etc.) instead
    #   of the indistinguishable "polygon" tag the old version used.
    # - insights[] (per-ticker sentiment + reasoning), keywords[], and
    #   publisher.homepage_url go into `polygon_metadata` JSON blob —
    #   surfaced by the news_summarizer for the LA briefing.
    pub_obj = art.get("publisher") if isinstance(art.get("publisher"), dict) else {}
    pub_name = (pub_obj.get("name") or "").strip() if pub_obj else ""
    # `source_prefix = "polygon:"` is preserved so downstream callers
    # can still filter for Polygon-originated rows even when the source
    # is the publisher name; the SQL pattern `source LIKE 'polygon:%'`
    # picks them all up cleanly.
    source_val = f"polygon:{pub_name}" if pub_name else "polygon"

    polygon_metadata: dict[str, Any] = {}
    if pub_obj.get("homepage_url"):
        polygon_metadata["publisher_homepage"] = pub_obj.get("homepage_url")
    if pub_obj.get("favicon_url"):
        polygon_metadata["publisher_favicon"] = pub_obj.get("favicon_url")
    if art.get("id"):
        polygon_metadata["polygon_id"] = art.get("id")
    keywords = art.get("keywords")
    if isinstance(keywords, list) and keywords:
        polygon_metadata["keywords"] = [str(k) for k in keywords if k]
    insights = art.get("insights")
    if isinstance(insights, list) and insights:
        # Trim each insight to the fields we need; the raw payload can
        # be large and we only care about ticker/sentiment/reasoning
        # downstream.
        trimmed: list[dict[str, Any]] = []
        for ins in insights:
            if not isinstance(ins, dict):
                continue
            trimmed.append({
                "ticker": str(ins.get("ticker") or "").upper() or None,
                "sentiment": ins.get("sentiment"),  # positive | negative | neutral
                "sentiment_reasoning": (ins.get("sentiment_reasoning") or "")[:600],
            })
        if trimmed:
            polygon_metadata["insights"] = trimmed

    return {
        "url": str(url).strip(),
        "source": source_val,
        "headline": headline,
        "body_excerpt": excerpt,
        "published_at": str(art.get("published_utc") or "").strip()
        or datetime.now(tz=timezone.utc).isoformat(),
        "related_symbols_hint": hint,
        "polygon_metadata": polygon_metadata or None,
    }
