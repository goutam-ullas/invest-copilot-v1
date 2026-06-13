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
    latest: list = []
    history: dict = {}
    informational: list = []
    informational_axis: str | None = None
    try:
        from app.engines.segment_engine import (
            get_segment_historicals, get_segment_history_multi_period,
        )
        eng = get_engine()
        with eng.connect() as c:
            latest = get_segment_historicals(sym, c, axis="product")
            history = get_segment_history_multi_period(sym, c, n_periods=n, axis="product")
            # Phase H4 follow-up (2026-05-17) — informational alternate-axis
            # rows (TSM technology nodes, etc.). Returned as a separate
            # block so the frontend can render them in their own panel
            # rather than mixing with reportable segments.
            informational = get_segment_historicals(sym, c, axis="informational")
            if informational:
                from sqlalchemy import text as _text
                axis_row = c.execute(_text(
                    "SELECT source FROM company_segments "
                    "WHERE symbol = :s AND segment_name LIKE 'info:%' "
                    "ORDER BY period_end DESC LIMIT 1"
                ), {"s": sym}).fetchone()
                if axis_row and axis_row[0]:
                    src = str(axis_row[0])
                    if src.startswith("informational_"):
                        informational_axis = src[len("informational_"):]
                # Strip the `info:<axis>:` prefix from names so the UI
                # gets clean labels (e.g. "3-nanometer" not
                # "info:technology:3-nanometer").
                for row in informational:
                    nm = str(row.get("name") or "")
                    parts = nm.split(":", 2)
                    if len(parts) == 3 and parts[0] == "info":
                        row["name"] = parts[2]
    except Exception as e:
        log.debug("segments(%s) failed: %s", sym, e)
    return {
        "symbol": sym,
        "latest": latest,
        "history": history,
        "informational": informational,
        "informational_axis": informational_axis,
    }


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
                    "source_label": "Dawo Research",
                    "source_url": None,
                })
    except Exception as e:
        log.debug("catalysts_plus LA catalysts(%s) failed: %s", sym, e)

    # Sort by days_out asc (nulls last)
    items.sort(key=lambda x: x.get("days_out") if x.get("days_out") is not None else 99999)

    # 2026-05-18 — macro context block. Reads the latest panel + regime
    # + geopolitics and shapes them for the UI's MacroContextBlock. Best-
    # effort — returns null when macro overlay is disabled or panel
    # empty, so the front-end can hide the section gracefully.
    macro_context = None
    try:
        from app.core.config import settings
        if getattr(settings, "MACRO_OVERLAY_ENABLED", True):
            macro_context = _build_macro_context_payload(sym, eng)
    except Exception as e:
        log.debug("catalysts_plus macro_context(%s) failed: %s", sym, e)

    return {"symbol": sym, "items": items, "macro_context": macro_context}


def _build_macro_context_payload(sym: str, eng) -> dict | None:
    """Shape macro panel + regime + geopolitics for the Catalysts tab UI.

    Returns None when the panel is empty.
    """
    try:
        from app.engines.macro_panel import get_latest_panel, get_trend
        from app.engines.macro_regime import (
            get_latest_regime,
            get_implication,
        )
        from app.engines.geopolitics_engine import get_latest_geopolitics
        from app.engines.symbol_enrichment import get_enriched_symbols
    except Exception:
        return None

    with eng.connect() as c:
        panel = get_latest_panel(c)
        if not panel:
            return None
        regime_row = get_latest_regime(c) or {}
        geo_row = get_latest_geopolitics(c) or {}

    # Symbol's sector for the implication line.
    try:
        enr = get_enriched_symbols([sym])
        sector = (enr or {}).get(sym, {}).get("sector")
    except Exception:
        sector = None

    def trend_label(indicator: str) -> dict | None:
        try:
            with eng.connect() as c:
                t = get_trend(indicator, lookback_days=90, conn=c)
            if not t:
                return None
            return {
                "direction": t.get("direction"),
                "change_90d": t.get("change"),
            }
        except Exception:
            return None

    indicators_payload = []

    if panel.get("dgs10") is not None:
        tr = trend_label("dgs10")
        indicators_payload.append({
            "label": "10Y Treasury",
            "value": f"{float(panel['dgs10']):.2f}%",
            "direction": (tr or {}).get("direction"),
            "tag": None,
        })

    if panel.get("t10y2y") is not None:
        v = float(panel["t10y2y"])
        indicators_payload.append({
            "label": "Curve (2s10s)",
            "value": f"{v * 100:.0f} bps",
            "direction": None,
            "tag": "inverted" if v < 0 else None,
        })

    if panel.get("bamlh0a0hym2") is not None:
        tr = trend_label("bamlh0a0hym2")
        indicators_payload.append({
            "label": "HY credit spread",
            "value": f"{float(panel['bamlh0a0hym2']):.0f}%",
            "direction": (tr or {}).get("direction"),
            "tag": None,
        })

    if panel.get("vixcls") is not None:
        v = float(panel["vixcls"])
        indicators_payload.append({
            "label": "VIX",
            "value": f"{v:.0f}",
            "direction": None,
            "tag": "elevated" if v > 25 else None,
        })

    geo_payload = None
    if geo_row:
        themes_raw = geo_row.get("active_themes") or []
        # Each theme is {theme, severity, regions} — flatten to strings.
        theme_strings: list[str] = []
        for t in themes_raw[:4]:
            if isinstance(t, dict) and t.get("theme"):
                theme_strings.append(str(t["theme"]))
            elif isinstance(t, str):
                theme_strings.append(t)
        geo_payload = {
            "stress_score": geo_row.get("stress_score"),
            "active_themes": theme_strings,
        }

    implication = ""
    try:
        implication = get_implication(regime_row.get("regime") or "expansion", sector)
    except Exception:
        pass

    return {
        "regime": regime_row.get("regime") or "expansion",
        "recession_prob": regime_row.get("recession_prob"),
        "active_signals": regime_row.get("active_signals") or [],
        "key_indicators": indicators_payload,
        "geopolitics": geo_payload,
        "sector_implication": implication,
        "sector": sector,
    }


# ---------------------------------------------------------------------------
# 8. Consolidated financials history (5–8yr trajectory from XBRL)
# ---------------------------------------------------------------------------

# Concept priority maps — first match wins per metric. Mirrors the
# pattern in forward_model.py's _CONCEPT_MAP. Older XBRL filings used
# `Revenues` / `SalesRevenueNet`; newer FASB ASC 606 filers use the
# `RevenueFromContractWithCustomer*` family.
_FIN_HISTORY_CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ],
    "cost_of_revenue": [
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": [
        "NetIncomeLoss",
        # GOOGL / AVGO sometimes tag annual net income only under this
        # alias (NetIncomeLossAvailableToCommonStockholdersBasic).
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ],
    "long_term_debt": [
        "LongTermDebtNoncurrent",
        "LongTermDebt",
    ],
    "short_term_debt": [
        "LongTermDebtCurrent",
        "ShortTermBorrowings",
        "CommercialPaper",
    ],
    # Phase B (2026-05-16) — cash flow + capital return concepts.
    # Already populated in company_facts_canonical by the XBRL pipeline;
    # forensic_signals.py + forward_model.py read these for other metrics.
    "op_cash_flow": [
        # FASB standard concept — handles both positive (provided) and
        # negative (used) cash flow. This is the one ALL big filers tag.
        # The non-"Used" variant ("NetCashProvidedByOperatingActivities")
        # is far less common in practice.
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ],
    "dividends_paid": [
        "PaymentsOfDividendsCommonStock",
        "PaymentsOfDividends",
    ],
    "buybacks_paid": [
        "PaymentsForRepurchaseOfCommonStock",
        "PaymentsForRepurchaseOfCommonStockNet",
    ],
}


def _load_consolidated_financials(sym: str, years: int = 8) -> list[dict]:
    """Read up to `years` annual fiscal-year rows from company_facts_canonical
    for the symbol; assemble a list of `{fy, period_end, revenue, op_income,
    net_income, gross_profit, cash, total_debt}` dicts sorted ascending.

    Missing concepts → None (frontend handles gracefully). For each metric,
    iterates the priority list and takes the first concept that has a value
    for the period. Income-statement totals (revenue/op_income/net_income)
    use fp='FY' rows (full-year); balance-sheet items use whatever was
    reported as of period_end. Gross profit falls back to revenue - cost_of_revenue
    when GrossProfit isn't a tagged concept (many tech filers).
    """
    eng = get_engine()
    try:
        with eng.connect() as conn:
            # Pull annual rows for all concepts of interest in one query.
            all_concepts = sorted({
                c for clist in _FIN_HISTORY_CONCEPTS.values() for c in clist
            })
            rows = conn.execute(
                text(
                    """
                    SELECT concept, fy, period_end, value
                    FROM company_facts_canonical
                    WHERE symbol = :sym
                      AND fp = 'FY'
                      AND concept = ANY(:concepts)
                      AND value IS NOT NULL
                      AND fy IS NOT NULL
                    ORDER BY period_end DESC, filed DESC
                    """
                ),
                {"sym": sym, "concepts": list(all_concepts)},
            ).fetchall()
    except Exception as e:
        log.debug("financials-history load(%s) failed: %s", sym, e)
        return []

    # Index by (fy, concept) → first (most recent filed) value
    by_fy_concept: dict[tuple[int, str], float] = {}
    fy_period_end: dict[int, str] = {}
    for r in rows:
        concept = str(r[0])
        try:
            fy = int(r[1])
        except Exception:
            continue
        pe = r[2]
        val = r[3]
        key = (fy, concept)
        if key in by_fy_concept:
            continue  # already took the freshest (ORDER BY filed DESC)
        try:
            by_fy_concept[key] = float(val) if val is not None else None  # type: ignore[assignment]
        except Exception:
            continue
        if fy not in fy_period_end and pe is not None:
            fy_period_end[fy] = str(pe)[:10]

    def _resolve(fy: int, metric: str) -> float | None:
        for c in _FIN_HISTORY_CONCEPTS.get(metric, []):
            v = by_fy_concept.get((fy, c))
            if v is not None:
                return float(v)
        return None

    out: list[dict] = []
    # Take the most recent `years` fiscal years that have at least
    # revenue OR operating income (so we don't surface BS-only stubs).
    all_fys = sorted({fy for (fy, _c) in by_fy_concept.keys()}, reverse=True)
    for fy in all_fys[:years]:
        rev = _resolve(fy, "revenue")
        op = _resolve(fy, "operating_income")
        ni = _resolve(fy, "net_income")
        if rev is None and op is None and ni is None:
            continue
        gross = _resolve(fy, "gross_profit")
        if gross is None and rev is not None:
            cor = _resolve(fy, "cost_of_revenue")
            if cor is not None:
                gross = rev - cor
        cash = _resolve(fy, "cash")
        ltd = _resolve(fy, "long_term_debt") or 0.0
        std = _resolve(fy, "short_term_debt") or 0.0
        total_debt = (ltd + std) if (ltd or std) else None

        # Phase B — cash flow + capital return. XBRL convention: outflows
        # are positive magnitudes for PaymentsTo*/PaymentsOf*. Normalize
        # absolute values so dividends/buybacks/capex always render as
        # positive (the chart implies the direction).
        ocf = _resolve(fy, "op_cash_flow")
        capex_raw = _resolve(fy, "capex")
        capex = abs(capex_raw) if capex_raw is not None else None
        fcf = (ocf - capex) if (ocf is not None and capex is not None) else None
        div_raw = _resolve(fy, "dividends_paid")
        dividends_paid = abs(div_raw) if div_raw is not None else None
        bb_raw = _resolve(fy, "buybacks_paid")
        buybacks_paid = abs(bb_raw) if bb_raw is not None else None

        out.append(
            {
                "fy": fy,
                "period_end": fy_period_end.get(fy),
                "revenue": rev,
                "operating_income": op,
                "net_income": ni,
                "gross_profit": gross,
                "cash": cash,
                "total_debt": total_debt,
                "op_cash_flow": ocf,
                "capex": capex,
                "fcf": fcf,
                "dividends_paid": dividends_paid,
                "buybacks_paid": buybacks_paid,
            }
        )
    out.sort(key=lambda r: r.get("fy") or 0)  # ascending
    return out


@router.get("/financials-history")
def financials_history(
    symbol: str,
    years: int = Query(8, ge=2, le=15),
    user_id: str = Depends(get_authenticated_user_id),
):
    """Annual consolidated financials trajectory for the symbol —
    revenue / op income / net income / gross profit / cash / total debt
    over the last `years` fiscal years from XBRL (company_facts_canonical).
    No new API calls; data is already ingested by the existing pipeline.

    Returns `{"symbol": "AAPL", "annual": [{fy, period_end, ...}, ...]}`.
    """
    sym = (symbol or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    return {"symbol": sym, "annual": _load_consolidated_financials(sym, years=years)}
