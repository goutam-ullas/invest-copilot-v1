"""Phase 6.1a — segment data engine.

Source-of-truth for the per-company, per-period, per-segment financials
that feed the LA's `segment_model` tool when it auto-seeds + the
6.1d segment-aware stress path.

Design:
- **Primary source**: FMP `/stable/revenue-product-segmentation` (free
  tier supported; the SEC companyfacts JSON does NOT expose XBRL
  `dimensions` so we cannot derive segments from it directly without
  parsing raw XBRL instance documents — too much engineering for V1).
- **Secondary source**: FMP `/stable/revenue-geographic-segmentation`
  for symbols where geo is the natural axis (banks, oil & gas).
  Stored alongside product segments with a distinguishing prefix
  ("geo:US+Canada", "geo:EMEA") so `segment_affected` matching can
  pick the right axis.
- **Margin**: FMP only emits revenue per segment. For per-segment
  margins, the LA falls back to consolidated company margin as a
  starting point (with the option to override per-segment via the
  existing `segment_model` `ebitda_margin` parameter when LA has
  Item 7 segment-margin data inline).

Disabled by default; activate with `SEGMENTS_ENGINE_ENABLED=1`. When
disabled, `get_segment_historicals` returns `[]` and `segment_model`
falls back to its current LA-driven path.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import text

log = logging.getLogger(__name__)

SEGMENTS_ENGINE_ENABLED = os.getenv("SEGMENTS_ENGINE_ENABLED", "1").lower() in ("1", "true", "yes")

# Skip persisting segments smaller than this fraction of total revenue —
# they're noise and would dilute the segment_affected matching.
_MIN_SEGMENT_REVENUE_PCT = 0.02  # 2%


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


# ---------------------------------------------------------------------------
# Refresh — pull from FMP, write to company_segments
# ---------------------------------------------------------------------------

def refresh_segments(symbols: list[str], region: str = "us") -> dict:
    """Pull latest product + geographic segmentation from FMP for each
    symbol; upsert into `company_segments`. Idempotent.

    Returns `{"ok": bool, "count": N, "no_data": M, "errors": [...]}`.
    Never raises.
    """
    if not SEGMENTS_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    symbols = symbols or []
    if not symbols:
        return {"ok": True, "count": 0}

    try:
        from ..integrations import fmp as fmp_client
        from ..db import get_engine
    except Exception as e:
        log.exception("segment_engine: import failed: %s", e)
        return {"ok": False, "error": str(e)}

    n_written = 0
    n_no_data = 0
    errors: list[str] = []

    eng = get_engine()
    is_sqlite = eng.dialect.name == "sqlite"

    with eng.connect() as conn:
        for raw_sym in symbols:
            sym = (raw_sym or "").strip().upper()
            if not sym:
                continue
            try:
                product = fmp_client.get_revenue_segmentation(sym) or []
                geo = fmp_client.get_geographic_segmentation(sym) or []

                if not product and not geo:
                    n_no_data += 1
                    continue

                wrote = _upsert_rows(conn, sym, product, prefix="", is_sqlite=is_sqlite)
                wrote += _upsert_rows(conn, sym, geo, prefix="geo:", is_sqlite=is_sqlite)
                n_written += wrote

            except Exception as e:
                errors.append(f"{sym}: {e}")
                log.warning("segment_engine refresh(%s): %s", sym, e)

        try:
            conn.commit()
        except Exception:
            pass

    return {
        "ok": True,
        "count": n_written,
        "no_data": n_no_data,
        "errors": errors[:10],  # cap at 10 to keep response sane
    }


def _upsert_rows(
    conn,
    symbol: str,
    fmp_rows: list[dict[str, Any]],
    *,
    prefix: str,
    is_sqlite: bool,
) -> int:
    """Translate FMP segmentation rows into company_segments upserts.

    Each FMP row:
        {"symbol": "UBER", "fiscalYear": 2025, "period": "FY",
         "date": "2025-12-31", "data": {"Delivery": 17.2e9, ...}}

    Skips segments smaller than _MIN_SEGMENT_REVENUE_PCT of the row's
    total revenue (noise filter).
    """
    if not fmp_rows:
        return 0

    n = 0
    now = _now_utc()
    for row in fmp_rows:
        period_end = str(row.get("date") or "").strip()
        if not period_end:
            continue
        fy = row.get("fiscalYear")
        fp = (row.get("period") or "").strip().upper()
        data = row.get("data") or {}
        if not isinstance(data, dict) or not data:
            continue

        total_rev = sum(
            float(v) for v in data.values()
            if isinstance(v, (int, float)) and v > 0
        )
        if total_rev <= 0:
            continue

        for seg_name, rev in data.items():
            try:
                rev_f = float(rev)
            except (TypeError, ValueError):
                continue
            if rev_f <= 0:
                continue
            if rev_f / total_rev < _MIN_SEGMENT_REVENUE_PCT:
                continue
            full_name = f"{prefix}{seg_name}".strip()
            if not full_name:
                continue
            params = {
                "sym": symbol,
                "pe": period_end,
                "name": full_name,
                "rev": rev_f,
                "src": "fmp_geo" if prefix.startswith("geo:") else "fmp",
                "fy": fy,
                "fp": fp,
                "now": now if is_sqlite else None,
            }
            try:
                if is_sqlite:
                    conn.execute(text("""
                        INSERT INTO company_segments
                          (symbol, period_end, segment_name, revenue,
                           source, fy, fp, updated_at)
                        VALUES (:sym, :pe, :name, :rev, :src, :fy, :fp, :now)
                        ON CONFLICT(symbol, period_end, segment_name) DO UPDATE SET
                          revenue   = excluded.revenue,
                          source    = excluded.source,
                          fy        = excluded.fy,
                          fp        = excluded.fp,
                          updated_at = excluded.updated_at
                    """), params)
                else:
                    conn.execute(text("""
                        INSERT INTO company_segments
                          (symbol, period_end, segment_name, revenue,
                           source, fy, fp, updated_at)
                        VALUES (:sym, :pe, :name, :rev, :src, :fy, :fp, now())
                        ON CONFLICT(symbol, period_end, segment_name) DO UPDATE SET
                          revenue    = EXCLUDED.revenue,
                          source     = EXCLUDED.source,
                          fy         = EXCLUDED.fy,
                          fp         = EXCLUDED.fp,
                          updated_at = now()
                    """), params)
                n += 1
            except Exception as e:
                log.debug("company_segments upsert skip %s/%s/%s: %s",
                          symbol, period_end, full_name, e)
    return n


# ---------------------------------------------------------------------------
# Read — used by analyst_tools.segment_model auto_seed + 6.1d stress path
# ---------------------------------------------------------------------------


def _consolidated_revenue_for_period(conn, sym: str, period_end: str | None) -> float | None:
    """Fetch consolidated company revenue around `period_end`. Used to
    detect parent-rollup overcounting in the segment list. Returns None
    when XBRL revenue is unavailable (dedup is skipped in that case)."""
    try:
        from .forward_model import _CONCEPT_MAP, _fetch_concept
        rev_series = _fetch_concept(sym, conn, _CONCEPT_MAP["revenue"], fp="FY", limit=5)
        if not rev_series:
            return None
        if period_end:
            for pe, val in rev_series:
                if pe == period_end:
                    return val
        return rev_series[0][1]  # most recent FY
    except Exception:
        return None


def _dedupe_segment_rollups(
    segments: list[dict[str, Any]],
    consolidated_revenue: float | None,
    sym: str,
) -> list[dict[str, Any]]:
    """Drop a parent segment when it's a roll-up of finer-grained siblings.

    Heuristic: when segment revenues sum to materially more than
    consolidated revenue (>10% overshoot), find the largest segment whose
    removal brings the remaining sum within ±10% of consolidated and drop
    it. Preserves the more granular breakdown, which is more useful for
    sum-of-parts modelling.

    Returns the segments unchanged when:
      - consolidated_revenue is unknown
      - total already within tolerance
      - no single parent explains the overshoot
    """
    if consolidated_revenue is None or consolidated_revenue <= 0:
        return segments
    total = sum((s.get("current_revenue") or 0) for s in segments)
    if total <= consolidated_revenue * 1.10:
        return segments

    sorted_segs = sorted(segments, key=lambda s: -(s.get("current_revenue") or 0))
    for i, candidate in enumerate(sorted_segs):
        rest = sorted_segs[:i] + sorted_segs[i + 1:]
        rest_sum = sum((s.get("current_revenue") or 0) for s in rest)
        if rest_sum <= 0:
            continue
        delta = abs(rest_sum - consolidated_revenue) / consolidated_revenue
        if delta < 0.10:
            log.info(
                "segment dedup %s: dropped '%s' (rev=%.0f) — without it "
                "sum %.0f matches consolidated %.0f (delta %.1f%%)",
                sym, candidate.get("name"), candidate.get("current_revenue", 0),
                rest_sum, consolidated_revenue, delta * 100,
            )
            # Recompute fraction_of_revenue against the deduped total so
            # downstream SOTP bars sum to ~100%.
            new_total = rest_sum
            out: list[dict[str, Any]] = []
            for s in rest:
                ns = dict(s)
                rev = ns.get("current_revenue") or 0
                ns["fraction_of_revenue"] = round(rev / new_total, 4) if new_total else 0
                out.append(ns)
            return out
    return segments


def get_segment_historicals(
    symbol: str,
    conn=None,
    *,
    axis: str = "product",
) -> list[dict[str, Any]]:
    """Return the most-recent period's segments for `symbol`, shaped for
    `_project_scenario(segments=...)` and `segment_model(segments=...)`.

    `axis` controls which segmentation cut is returned:
      - "product" (default): product segments only (excludes geo:* rows)
      - "geo": geographic segments only
      - "both": product + geo (mixed; useful for diagnostics, rarely for DCF)

    Returns:
        [
          {"name": "Mobility", "current_revenue": 29670000000.0,
           "fraction_of_revenue": 0.57, "fy": 2025, "fp": "FY"},
          ...
        ]

    Empty list when:
      - SEGMENTS_ENGINE_ENABLED is off
      - no segment data has been ingested for this symbol
      - the latest period has only one segment (single-segment companies
        don't benefit from sum-of-parts modelling)
    """
    if not SEGMENTS_ENGINE_ENABLED:
        return []

    sym = (symbol or "").strip().upper()
    if not sym:
        return []

    owns_conn = conn is None
    if owns_conn:
        from ..db import get_engine
        eng = get_engine()
        conn = eng.connect()

    try:
        # Resolve the most recent period_end with at least 2 segments.
        # Phase H4 follow-up (2026-05-17): `info:` prefix carries the
        # informational alternate-axis breakdowns (TSM technology nodes,
        # AAPL product lines on a single-segment filer). Treat them
        # symmetrically to `geo:` — exclude from product axis, expose
        # via axis="informational".
        if axis == "product":
            where_axis = "AND segment_name NOT LIKE 'geo:%' AND segment_name NOT LIKE 'info:%'"
        elif axis == "geo":
            where_axis = "AND segment_name LIKE 'geo:%'"
        elif axis == "informational":
            where_axis = "AND segment_name LIKE 'info:%'"
        else:
            where_axis = ""

        latest_row = conn.execute(text(f"""
            SELECT period_end FROM company_segments
            WHERE symbol = :s
              {where_axis}
            ORDER BY period_end DESC
            LIMIT 1
        """), {"s": sym}).fetchone()
        if not latest_row:
            return []
        latest_pe = latest_row[0]

        rows = conn.execute(text(f"""
            SELECT segment_name, revenue, operating_income, ebitda, fy, fp
            FROM company_segments
            WHERE symbol = :s AND period_end = :pe
              {where_axis}
            ORDER BY revenue DESC NULLS LAST
        """), {"s": sym, "pe": latest_pe}).fetchall()

        if not rows or len(rows) < 2:
            return []

        total_rev = sum(float(r[1] or 0) for r in rows)
        if total_rev <= 0:
            return []

        out: list[dict[str, Any]] = []
        for r in rows:
            rev = float(r[1] or 0)
            if rev <= 0:
                continue
            entry: dict[str, Any] = {
                "name": str(r[0]),
                "current_revenue": rev,
                "fraction_of_revenue": round(rev / total_rev, 4),
            }
            if r[2] is not None:
                entry["operating_income"] = float(r[2])
                if rev > 0:
                    entry["operating_margin"] = round(float(r[2]) / rev, 4)
            if r[3] is not None:
                entry["ebitda"] = float(r[3])
                if rev > 0:
                    entry["ebitda_margin"] = round(float(r[3]) / rev, 4)
            entry["fy"] = r[4]
            entry["fp"] = r[5]
            out.append(entry)

        # 2026-05-17 — drop parent-rollup segments to avoid double-counting.
        # FMP's product-segment feed sometimes returns parent + child rows
        # flat in the same array (e.g. GOOGL has "Google Services"
        # alongside "Google Search & Other" + "YouTube Advertising" +
        # "Google Network" — Services IS the sum of those children).
        # Without dedup, SOTP bars sum to >100%.
        if axis == "product" and len(out) >= 3:
            consolidated = _consolidated_revenue_for_period(conn, sym, str(latest_pe))
            out = _dedupe_segment_rollups(out, consolidated, sym)
        return out
    except Exception as e:
        log.debug("get_segment_historicals(%s) failed: %s", sym, e)
        return []
    finally:
        if owns_conn and conn is not None:
            conn.close()


def get_segment_history_multi_period(
    symbol: str,
    conn=None,
    *,
    n_periods: int = 5,
    axis: str = "product",
) -> dict[str, list[dict[str, Any]]]:
    """Return up to N most-recent periods of segment data, keyed by period_end.

    Used by 6.1d (segment-aware stress) when computing segment-level
    historical CAGR for use as a baseline projection.

    Output:
        {
          "2025-12-31": [{"name": "Mobility", "revenue": 29.67e9}, ...],
          "2024-12-31": [{"name": "Mobility", "revenue": 25.09e9}, ...],
          ...
        }
    """
    if not SEGMENTS_ENGINE_ENABLED:
        return {}

    sym = (symbol or "").strip().upper()
    if not sym:
        return {}

    owns_conn = conn is None
    if owns_conn:
        from ..db import get_engine
        eng = get_engine()
        conn = eng.connect()

    try:
        if axis == "product":
            where_axis = "AND segment_name NOT LIKE 'geo:%' AND segment_name NOT LIKE 'info:%'"
        elif axis == "geo":
            where_axis = "AND segment_name LIKE 'geo:%'"
        elif axis == "informational":
            where_axis = "AND segment_name LIKE 'info:%'"
        else:
            where_axis = ""

        # Top N periods
        periods = [r[0] for r in conn.execute(text(f"""
            SELECT DISTINCT period_end FROM company_segments
            WHERE symbol = :s {where_axis}
            ORDER BY period_end DESC LIMIT :n
        """), {"s": sym, "n": int(n_periods)}).fetchall()]
        if not periods:
            return {}

        out: dict[str, list[dict[str, Any]]] = {}
        for pe in periods:
            rows = conn.execute(text(f"""
                SELECT segment_name, revenue, operating_income, capex, source
                FROM company_segments
                WHERE symbol = :s AND period_end = :pe {where_axis}
                ORDER BY revenue DESC NULLS LAST
            """), {"s": sym, "pe": pe}).fetchall()
            out[str(pe)] = [
                {
                    "name": str(r[0]),
                    "revenue": float(r[1] or 0),
                    # Phase C — operating_income + capex when populated by
                    # the Item 7 MD&A extractor. Null when absent.
                    "operating_income": float(r[2]) if r[2] is not None else None,
                    "capex": float(r[3]) if r[3] is not None else None,
                    # which cut the row belongs to (fmp product lines, the 10-K
                    # segment note, xbrl): a partition may not mix cuts
                    "source": str(r[4]) if r[4] is not None else None,
                }
                for r in rows if r[1] is not None
            ]
        return out
    except Exception as e:
        log.debug("get_segment_history_multi_period(%s) failed: %s", sym, e)
        return {}
    finally:
        if owns_conn and conn is not None:
            conn.close()


# ---------------------------------------------------------------------------
# Scheduler entry point
# ---------------------------------------------------------------------------

def run_segments_refresh(limit: int | None = None, region: str = "us") -> dict:
    """Refresh segment data for the analysis-eligible universe (or all
    `screen_results` symbols when eligibility helper unavailable).

    Called from the weekly scheduler job at Sunday 03:50 UTC.
    """
    if not SEGMENTS_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        from .analysis_eligibility import get_analysis_eligible_symbols
        symbols = list(get_analysis_eligible_symbols(region=region))
    except Exception:
        try:
            from ..db import get_engine
            eng = get_engine()
            with eng.connect() as conn:
                rows = conn.execute(text(
                    "SELECT DISTINCT symbol FROM screen_results "
                    "WHERE symbol IS NOT NULL"
                )).fetchall()
            symbols = [str(r[0]).upper() for r in rows if r[0]]
        except Exception as e:
            return {"ok": False, "error": f"symbol_resolution: {e}"}

    if limit and limit > 0:
        symbols = symbols[:limit]

    return refresh_segments(symbols=symbols, region=region)
