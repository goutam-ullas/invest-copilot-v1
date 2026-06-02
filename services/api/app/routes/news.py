"""News events endpoints for the Macro tab + symbol pages.

Reads the existing news_events / news_event_symbol_link / news_articles_raw
pipeline. Ingestion (`news_ingestion.py`) + classification
(`news_classifier.py`) already run on a 15-min cadence during market
hours — this module exposes that data to the frontend.

Two routes:

  GET /engines/news/macro-stream?hours=72&region=US
      Top material macro/policy/geopolitical events across the universe
      for the Macro tab event strip. Filters to event_type IN
      ('macro_pivot', 'geopolitical', 'regulatory_action') AND
      severity IN ('high','severe').

  GET /engines/news/events?symbol=AAPL&severity_min=high&hours=168
      Symbol-scoped event timeline for the symbol-page Catalysts tab.
      Joins news_event_symbol_link by symbol, includes all event types.

Both endpoints return ordered-by-severity-then-date arrays. Empty list
when nothing matches (UI shows a "no recent events" empty state).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from app.core.user_scope import get_authenticated_user_id
from app.db import get_engine
from app.engines.news_sources._textutil import strip_html

log = logging.getLogger(__name__)

router = APIRouter(prefix="/engines/news", tags=["news"])


_SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "severe": 4}

_MACRO_EVENT_TYPES = ("macro_pivot", "geopolitical", "regulatory_action")


def _row_to_event(row: Any) -> dict[str, Any]:
    """Shape a joined row into the API event payload."""
    d = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
    affected_csv = d.get("affected_symbols") or ""
    industries_csv = d.get("industries_touched") or ""
    return {
        "article_id": d.get("article_id"),
        "event_type": d.get("event_type"),
        "severity": d.get("severity"),
        "rationale": d.get("rationale"),
        "horizon_impact_days": d.get("horizon_impact_days"),
        "classified_at": str(d.get("classified_at") or ""),
        "headline": strip_html(d.get("headline")),
        "url": d.get("url"),
        "source": d.get("source"),
        "published_at": str(d.get("published_at") or ""),
        "affected_symbols": [s.strip().upper() for s in affected_csv.split(",") if s.strip()],
        "industries_touched": [s.strip() for s in industries_csv.split(",") if s.strip()],
        # Optional join field (only present on /events?symbol=...).
        "relevance": d.get("relevance"),
    }


def _severity_filter_clause(severity_min: str) -> str:
    """Build a SQL IN-clause string for severity≥severity_min."""
    rank = _SEVERITY_RANK.get(severity_min.lower(), 3)
    allowed = [s for s, r in _SEVERITY_RANK.items() if r >= rank]
    if not allowed:
        allowed = ["high", "severe"]
    return "(" + ",".join(f"'{s}'" for s in allowed) + ")"


@router.get("/macro-stream")
def macro_stream(
    hours: int = Query(72, ge=1, le=720, description="Lookback window in hours"),
    severity_min: str = Query("high", pattern="^(high|severe)$"),
    limit: int = Query(20, ge=1, le=100),
    region: str = Query("US", pattern="^(US|EU|GB|JP|CN|global)$"),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Macro / policy / geopolitical events for the Macro tab event strip.

    region is accepted for forward-compat but currently does not filter
    (news_events doesn't carry a region tag). Returned events list
    industries_touched which lets the UI tag region inference downstream
    once we add region-aware classification.
    """
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    severity_in = _severity_filter_clause(severity_min)
    event_in = "(" + ",".join(f"'{t}'" for t in _MACRO_EVENT_TYPES) + ")"
    eng = get_engine()
    try:
        with eng.connect() as conn:
            rows = conn.execute(
                text(f"""
                    SELECT e.article_id, e.event_type, e.severity, e.rationale,
                           e.horizon_impact_days, e.classified_at,
                           e.affected_symbols, e.industries_touched,
                           a.headline, a.url, a.source, a.published_at
                      FROM news_events e
                      JOIN news_articles_raw a ON a.id = e.article_id
                     WHERE e.is_material = 1
                       AND e.severity IN {severity_in}
                       AND e.event_type IN {event_in}
                       AND e.classified_at >= :since
                     ORDER BY
                       CASE e.severity
                         WHEN 'severe' THEN 4
                         WHEN 'high'   THEN 3
                         WHEN 'medium' THEN 2
                         ELSE 1
                       END DESC,
                       e.classified_at DESC
                     LIMIT :lim
                """),
                {"since": since, "lim": limit},
            ).fetchall()
    except Exception as e:
        log.warning("news.macro_stream failed: %s", e)
        return {"events": [], "asof": datetime.now(timezone.utc).isoformat(), "region": region, "error": "warming_up"}

    return {
        "events": [_row_to_event(r) for r in rows],
        "asof": datetime.now(timezone.utc).isoformat(),
        "region": region,
        "lookback_hours": hours,
    }


@router.get("/events")
def symbol_events(
    symbol: str = Query(..., min_length=1, max_length=20),
    hours: int = Query(168, ge=1, le=2160, description="Lookback in hours (default 7d, max 90d)"),
    severity_min: str = Query("medium", pattern="^(low|medium|high|severe)$"),
    limit: int = Query(25, ge=1, le=100),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Symbol-scoped event timeline for the symbol-page Catalysts tab.

    Joins through news_event_symbol_link so adjacent + sector_wide
    events also surface. Caller can filter on `relevance` field client-side
    if they want direct-only.
    """
    sym = symbol.strip().upper()
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    severity_in = _severity_filter_clause(severity_min)
    eng = get_engine()
    try:
        with eng.connect() as conn:
            rows = conn.execute(
                text(f"""
                    SELECT e.article_id, e.event_type, e.severity, e.rationale,
                           e.horizon_impact_days, e.classified_at,
                           e.affected_symbols, e.industries_touched,
                           a.headline, a.url, a.source, a.published_at,
                           l.relevance
                      FROM news_event_symbol_link l
                      JOIN news_events e ON e.article_id = l.article_id
                      JOIN news_articles_raw a ON a.id = e.article_id
                     WHERE l.symbol = :sym
                       AND e.is_material = 1
                       AND e.severity IN {severity_in}
                       AND e.classified_at >= :since
                     ORDER BY
                       CASE e.severity
                         WHEN 'severe' THEN 4
                         WHEN 'high'   THEN 3
                         WHEN 'medium' THEN 2
                         ELSE 1
                       END DESC,
                       e.classified_at DESC
                     LIMIT :lim
                """),
                {"sym": sym, "since": since, "lim": limit},
            ).fetchall()
    except Exception as e:
        log.warning("news.symbol_events(%s) failed: %s", sym, e)
        return {"symbol": sym, "events": [], "asof": datetime.now(timezone.utc).isoformat(), "error": "warming_up"}

    return {
        "symbol": sym,
        "events": [_row_to_event(r) for r in rows],
        "asof": datetime.now(timezone.utc).isoformat(),
        "lookback_hours": hours,
    }
