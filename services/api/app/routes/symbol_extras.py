"""Phase 7 PR 3 — per-symbol lazy-fetch endpoints.

Thin wrappers over existing tables / helpers; no new engine logic.
Mounted under the same `/engines` prefix as the main analyst router
so the frontend fetchers can reuse the existing auth + base URL.

Endpoints:
  GET /engines/analyst/filing-risks?symbol=X
  GET /engines/analyst/filing-opportunities?symbol=X
  GET /engines/analyst/transcript-signals?symbol=X
  GET /engines/analyst/guidance-trajectory?symbol=X&n=4
  GET /engines/analyst/guidance-track-record?symbol=X
  GET /engines/analyst/segments?symbol=X&n=4
  GET /engines/analyst/catalysts-plus?symbol=X

All gated on `get_authenticated_user_id` (Supabase JWT). Each returns
an empty-shaped payload when the underlying table has no row for the
symbol — frontend renders an "empty state" rather than a 404.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from app.core.user_scope import get_authenticated_user_id
from app.db import get_engine

log = logging.getLogger(__name__)

router = APIRouter(prefix="/engines/analyst", tags=["symbol-extras"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _coerce_json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return None
    return None


def _flatten_categories(row: dict, categories: list[str]) -> list[dict]:
    """Return a flat list of items, each tagged with its category."""
    items: list[dict] = []
    for cat in categories:
        raw = _coerce_json(row.get(cat))
        if isinstance(raw, list):
            for it in raw:
                if isinstance(it, dict):
                    it_copy = dict(it)
                    it_copy.setdefault("category", cat)
                    items.append(it_copy)
    return items


# ---------------------------------------------------------------------------
# 1. Filing risks (Item 1A, 6 categories)
# ---------------------------------------------------------------------------

@router.get("/filing-risks")
def filing_risks(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    categories = [
        "technology_risk", "regulatory_risk", "competitive_risk",
        "supply_chain_risk", "macro_risk", "operational_risk",
    ]
    eng = get_engine()
    with eng.connect() as c:
        row = c.execute(text(
            f"SELECT as_of, accession_no, disruption_flag, summary, "
            f"{', '.join(categories)} FROM filing_risk_factors "
            f"WHERE symbol = :s ORDER BY as_of DESC LIMIT 1"
        ), {"s": sym}).mappings().first()
    if not row:
        return {
            "symbol": sym, "as_of": None, "accession_no": None,
            "disruption_flag": False, "summary": None, "items": [],
        }
    items = _flatten_categories(dict(row), categories)
    return {
        "symbol": sym,
        "as_of": row["as_of"],
        "accession_no": row.get("accession_no"),
        "disruption_flag": bool(row.get("disruption_flag")),
        "summary": row.get("summary"),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 2. Filing opportunities (Item 7 MD&A, 5 categories + disruption_winner)
# ---------------------------------------------------------------------------

@router.get("/filing-opportunities")
def filing_opportunities(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    categories = [
        "technology_opportunity", "regulatory_tailwind", "market_expansion",
        "demand_tailwind", "competitive_advantage",
    ]
    eng = get_engine()
    with eng.connect() as c:
        row = c.execute(text(
            f"SELECT as_of, accession_no, disruption_winner, summary, "
            f"{', '.join(categories)} FROM filing_opportunities "
            f"WHERE symbol = :s ORDER BY as_of DESC LIMIT 1"
        ), {"s": sym}).mappings().first()
    if not row:
        return {
            "symbol": sym, "as_of": None, "accession_no": None,
            "disruption_winner": False, "summary": None, "items": [],
        }
    items = _flatten_categories(dict(row), categories)
    return {
        "symbol": sym,
        "as_of": row["as_of"],
        "accession_no": row.get("accession_no"),
        "disruption_winner": bool(row.get("disruption_winner")),
        "summary": row.get("summary"),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 3. Latest transcript signals (Pro-gated in frontend)
# ---------------------------------------------------------------------------

@router.get("/transcript-signals")
def transcript_signals(
    symbol: str,
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    try:
        from app.engines.transcript_extraction import get_latest_transcript_signals
        row = get_latest_transcript_signals(sym)
    except Exception as e:
        log.debug("transcript_signals(%s) failed: %s", sym, e)
        row = None
    if not row:
        return {"symbol": sym, "signals": None}
    return {"symbol": sym, "signals": row}


# ---------------------------------------------------------------------------
# 4. Guidance trajectory (4-quarter pattern)
# ---------------------------------------------------------------------------

@router.get("/guidance-trajectory")
def guidance_trajectory(
    symbol: str,
    n: int = Query(4, ge=1, le=12),
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    try:
        from app.engines.transcript_extraction import get_guidance_trajectory as _gt
        trajectory = _gt(sym, n_quarters=n)
    except Exception as e:
        log.debug("guidance_trajectory(%s) failed: %s", sym, e)
        trajectory = {
            "directions": [], "n_quarters": 0, "pattern": "insufficient",
            "consecutive_raises": 0, "consecutive_cuts": 0,
        }
    return {"symbol": sym, "trajectory": trajectory}


# ---------------------------------------------------------------------------
# 5. Management guidance track record (beat/miss history)
# ---------------------------------------------------------------------------

@router.get("/guidance-track-record")
def guidance_track_record(
    symbol: str,
    lookback_quarters: int = Query(8, ge=1, le=20),
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    try:
        from app.engines.quant_briefing import get_guidance_track_record as _gtr
        eng = get_engine()
        with eng.connect() as c:
            record = _gtr(sym, c, lookback_quarters=lookback_quarters)
    except Exception as e:
        log.debug("guidance_track_record(%s) failed: %s", sym, e)
        record = {
            "quarters_evaluated": 0, "n_met": 0, "n_miss": 0, "n_beat": 0,
            "reliability_score": None, "recent_streak": None,
            "guidance_credibility_band": "INSUFFICIENT", "data_source": "none",
        }
    return {"symbol": sym, "record": record}


# ---------------------------------------------------------------------------
# 6. Segment revenue / history (FMP-fed)
# ---------------------------------------------------------------------------

@router.get("/segments")
def segments(
    symbol: str,
    n: int = Query(4, ge=1, le=8),
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    try:
        from app.engines.segment_engine import (
            get_segment_historicals, get_segment_history_multi_period,
        )
        eng = get_engine()
        with eng.connect() as c:
            latest = get_segment_historicals(sym, c, axis="product")
            history = get_segment_history_multi_period(sym, c, n_periods=n, axis="product")
    except Exception as e:
        log.debug("segments(%s) failed: %s", sym, e)
        latest, history = [], {}
    return {"symbol": sym, "latest": latest, "history": history}


# ---------------------------------------------------------------------------
# 7. Catalysts-plus (merge checklist.catalysts[] + earnings_calendar)
# ---------------------------------------------------------------------------

@router.get("/catalysts-plus")
def catalysts_plus(
    symbol: str,
    days: int = Query(180, ge=7, le=365),
    user_id: str = Depends(get_authenticated_user_id),
):
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")

    from datetime import date, timedelta
    today = date.today()
    end = today + timedelta(days=days)

    eng = get_engine()
    items: list[dict] = []

    # Earnings calendar rows
    try:
        with eng.connect() as c:
            rows = c.execute(text(
                "SELECT report_date, period_type, period_end "
                "FROM earnings_calendar WHERE symbol = :s "
                "  AND report_date >= :today AND report_date <= :end "
                "ORDER BY report_date ASC LIMIT 8"
            ), {"s": sym, "today": today.isoformat(), "end": end.isoformat()}).fetchall()
        for r in rows:
            rd = r[0]
            pt = r[1] or "Q?"
            pe = r[2]
            try:
                days_out = (date.fromisoformat(str(rd)) - today).days
            except Exception:
                days_out = None
            # Phase 7.25/B2 — citation metadata. Earnings dates come from
            # Finnhub's earnings-calendar feed, which in turn scrapes the
            # company's 8-K / press-release. Yahoo Finance provides a
            # reliable public lookup for the event page.
            items.append({
                "date": rd,
                "type": "earnings",
                "title": f"{pt} earnings",
                "description": f"Period ending {pe}" if pe else None,
                "days_out": days_out,
                "source": "earnings_calendar",
                "source_label": "Earnings calendar",
                "source_url": f"https://finance.yahoo.com/calendar/earnings?symbol={sym}",
            })
    except Exception as e:
        log.debug("catalysts_plus earnings_calendar(%s) failed: %s", sym, e)

    # LA-surfaced catalysts from the checklist
    try:
        from app.engines.analyst import get_research
        row = get_research(symbol=sym, run_ts=None, region="us", user_id=user_id)
        checklist = _coerce_json(row.get("checklist_json")) or {} if row else {}
        la_cats = checklist.get("catalysts") or []
        if isinstance(la_cats, list):
            for c in la_cats:
                if not isinstance(c, dict):
                    continue
                # Dedupe against earnings rows (rough: same date + type=earnings)
                is_earn = (c.get("type") == "earnings") or "earnings" in str(c.get("title", "")).lower()
                if is_earn and any(
                    e.get("date") == c.get("date") for e in items if e.get("type") == "earnings"
                ):
                    continue
                rd = c.get("date")
                days_out = None
                try:
                    if rd:
                        days_out = (date.fromisoformat(str(rd)[:10]) - today).days
                except Exception:
                    pass
                items.append({
                    "date": rd,
                    "type": c.get("type") or "event",
                    "title": c.get("title"),
                    "description": c.get("description") or c.get("thesis_relevance"),
                    "days_out": days_out,
                    "source": "lead_analyst",
                    # Phase 7.25/B2 — the LA surfaced this from its scenario
                    # authoring; the source line points the reader at the
                    # underlying verdict as the provenance.
                    "source_label": "LA verdict",
                    "source_url": None,
                })
    except Exception as e:
        log.debug("catalysts_plus LA catalysts(%s) failed: %s", sym, e)

    # Sort by days_out asc (nulls last)
    items.sort(key=lambda x: x.get("days_out") if x.get("days_out") is not None else 99999)
    return {"symbol": sym, "items": items}
