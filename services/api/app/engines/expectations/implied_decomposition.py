"""What each segment must do for the implied group growth to happen.

The expectations block tells a reader that the price needs, say, 17% group
revenue CAGR. Almost nobody can hold a view on that. They can hold a view on
whether Azure keeps compounding near 30%. This turns the aggregate into the
per-segment requirement behind it, which is what makes the headline question
answerable instead of rhetorical.

THE ALLOCATION RULE, and why it is this one. Splitting a group requirement
across segments needs an assumption, and a free one would re-introduce exactly
the arbitrary weighting the blend was retired for. So: hold every OTHER segment
at its own trailing history and solve for the one in question.

    required_k = [ (R_total(1+g)^n - SUM_{i!=k} R_i(1+b_i)^n ) / R_k ]^(1/n) - 1

Each segment is asked the same question in turn -- "if the rest of the business
does what it has been doing, what does THIS have to do?" -- so nothing is
allocated by judgement. The base rates are the segments' own measured CAGRs,
not a cohort prior, because a segment is not a company and has no cohort.

RECONCILIATION IS A HARD GATE. `company_segments` mixes taxonomies: a filer
that reports both operating segments and product lines lands both in the table,
and MSFT's rows sum to 2.00x company revenue while AMZN's sum to 1.99x, LI's to
6.99x and MET's to 0.03x. `fraction_of_revenue` normalises to 1.000 regardless,
which hides all of it. Measured across ru:v2 on 2026-08-28: only 46 of 122
names reconcile within +/-5%. Decomposing unreconciled segments would allocate
real requirements to fabricated weights, so those names are refused with the
ratio stated.

Engine pattern: returns `dict`, never raises.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

_RECONCILE_LO = 0.95
_RECONCILE_HI = 1.05
_MIN_SEGMENTS = 2
_MIN_HISTORY_YEARS = 3
# Beyond these a "requirement" stops being informative and starts being an
# artefact of a small denominator.
_ABSURD_HI = 1.50
_ABSURD_LO = -0.50


def _cagr(first: float, last: float, years: float) -> float | None:
    if first is None or last is None or first <= 0 or years <= 0:
        return None
    if last <= 0:
        return -0.99
    try:
        return (last / first) ** (1.0 / years) - 1.0
    except Exception:
        return None


def _segment_base_rates(conn, symbol: str, lookback: int = 5) -> dict[str, float]:
    """Each segment's own trailing revenue CAGR, from its reported history."""
    from sqlalchemy import text
    out: dict[str, float] = {}
    try:
        rows = conn.execute(text(
            "SELECT segment_name, fy, revenue FROM company_segments "
            "WHERE symbol = :s AND fp = 'FY' AND revenue IS NOT NULL "
            "ORDER BY segment_name, fy"
        ), {"s": symbol.upper()}).fetchall()
    except Exception as e:
        log.warning("segment base rates unavailable for %s: %s", symbol, e)
        return out

    by_seg: dict[str, list[tuple[int, float]]] = {}
    for name, fy, rev in rows:
        try:
            by_seg.setdefault(str(name), []).append((int(fy), float(rev)))
        except (TypeError, ValueError):
            continue

    for name, series in by_seg.items():
        series.sort()
        series = series[-(lookback + 1):]
        if len(series) < _MIN_HISTORY_YEARS:
            continue
        g = _cagr(series[0][1], series[-1][1], series[-1][0] - series[0][0])
        if g is not None:
            out[name] = g
    return out


def decompose_implied_growth(
    symbol: str,
    implied_group_cagr: float | None,
    conn: Any = None,
    years: int = 5,
) -> dict:
    """Per-segment requirement implied by a group growth rate."""
    if implied_group_cagr is None:
        return {"ok": False, "reason": "no_implied_growth"}

    owns = False
    try:
        if conn is None:
            from ...db import get_engine
            conn = get_engine().connect()
            owns = True

        from ..segment_engine import get_segment_historicals
        from ..forward_model import _extract_historical

        segs = get_segment_historicals(symbol) or []
        if len(segs) < _MIN_SEGMENTS:
            return {"ok": False, "reason": "too_few_segments", "n": len(segs)}

        seg_sum = sum(float(s.get("current_revenue") or 0) for s in segs)
        total = float((_extract_historical(symbol, conn) or {}).get("latest_revenue") or 0)
        if total <= 0 or seg_sum <= 0:
            return {"ok": False, "reason": "no_revenue_base"}

        ratio = seg_sum / total
        if not (_RECONCILE_LO <= ratio <= _RECONCILE_HI):
            # Mixed taxonomies or missing segments. Refuse rather than allocate
            # a real requirement across weights that do not describe the company.
            return {
                "ok": False,
                "reason": "segments_do_not_reconcile",
                "segment_sum": round(seg_sum, 0),
                "company_revenue": round(total, 0),
                "ratio": round(ratio, 3),
                "note": ("segment rows sum to "
                         f"{ratio:.2f}x company revenue — the filer's taxonomies "
                         "overlap or are incomplete, so shares here are not a "
                         "partition of the business"),
            }

        base = _segment_base_rates(conn, symbol)
        g = float(implied_group_cagr)
        target_total = total * (1.0 + g) ** years

        out_segs: list[dict] = []
        for s in segs:
            name = str(s.get("name") or "")
            rk = float(s.get("current_revenue") or 0)
            if rk <= 0:
                continue
            others_future = 0.0
            missing_base = False
            for o in segs:
                if o is s:
                    continue
                ro = float(o.get("current_revenue") or 0)
                if ro <= 0:
                    continue
                b = base.get(str(o.get("name") or ""))
                if b is None:
                    missing_base = True
                    continue
                others_future += ro * (1.0 + b) ** years
            residual = target_total - others_future
            required = _cagr(rk, residual, years) if residual > 0 else None
            own = base.get(name)
            row = {
                "name": name,
                "revenue": round(rk, 0),
                "share_of_revenue": round(rk / total, 4),
                "own_trailing_cagr": round(own, 4) if own is not None else None,
                "required_cagr": round(required, 4) if required is not None else None,
                "others_held_at_own_history": not missing_base,
            }
            if required is not None and own is not None:
                row["gap_vs_own_history_pp"] = round((required - own) * 100, 1)
            if required is None:
                row["note"] = ("the rest of the business alone already exceeds the "
                               "implied total — this segment is not the constraint")
            elif required > _ABSURD_HI or required < _ABSURD_LO:
                row["note"] = ("requirement is outside a meaningful range; the "
                               "segment is too small to carry the group")
            out_segs.append(row)

        if not out_segs:
            return {"ok": False, "reason": "no_usable_segments"}

        out_segs.sort(key=lambda r: -(r.get("share_of_revenue") or 0))
        return {
            "ok": True,
            "years": years,
            "implied_group_cagr": round(g, 4),
            "company_revenue": round(total, 0),
            "reconciliation": {"ratio": round(ratio, 3), "segment_sum": round(seg_sum, 0)},
            "segments": out_segs,
            "basis": ("each segment's requirement assumes every OTHER segment grows "
                      "at its own trailing CAGR, so nothing is allocated by judgement"),
        }
    except Exception as e:
        log.warning("decompose_implied_growth(%s) failed: %s", symbol, e)
        return {"ok": False, "reason": f"{type(e).__name__}"}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
