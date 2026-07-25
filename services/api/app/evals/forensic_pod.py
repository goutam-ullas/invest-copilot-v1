# app/evals/forensic_pod.py
"""FORENSIC / EARNINGS-QUALITY pod — the Sloan ACCRUALS anomaly, cross-sectional L/S.

A distinct earnings-quality inefficiency: firms whose earnings are driven by ACCRUALS (net income far above
operating cash flow) systematically underperform; low-accrual (cash-backed) earners outperform. Orthogonal to
price momentum and to sell-side attention (it is a balance-sheet-quality signal). DETERMINISTIC + PIT from SEC
`company_facts` bounded by `filed <= anchor` (the filing date the numbers became public) — so a historical
backfill IS a clean backtest (no LLM firewall). Company facts are deep (2006+, ~2,170 names).

SIGNAL (per anchor, PIT): accruals_ratio = (NetIncome_FY - OperatingCashFlow_FY) / avg(Assets_FY, Assets_FY-1),
using only FY facts with filed <= anchor (and period_end <= anchor, guarding the dirty future-dated rows the DB
carries). Pod score = -accruals_ratio (LONG low-accrual / cash-backed earners, SHORT high-accrual). Slow anomaly
-> ~1y horizon.

Plugs into the pod harness: {symbol: score} -> book_construction.book_weights -> paper_book_positions
(book_type='forensic_quality', own model_version 'forensic_quality:v1') -> write-once sealed -> settle -> combined_book.
NEVER trades or moves money.

    python -m app.evals.forensic_pod backtest    # annual walk-forward (2010+) + corr_to_SPY
    python -m app.evals.forensic_pod snapshot      # persist + seal today's forensic book (free)
"""
from __future__ import annotations

import json
import logging
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

FORENSIC_MODEL_VERSION = "forensic_quality:v1"
FORENSIC_HORIZON_DAYS = 252     # the accruals anomaly is a slow, ~annual-rebalance effect
_NI = ["NetIncomeLoss"]
_CFO = ["NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]
_ASSETS = ["Assets"]


def _pit_fy_values(conn, sym: str, concepts, anchor: str, *, n: int = 2) -> list[float]:
    """Up to n most-recent FY values for the first concept that has them, PIT: filed <= anchor AND
    period_end <= anchor (the latter guards the dirty future-dated period_end rows). Deduped by period_end
    (latest filing wins). Never raises."""
    for concept in concepts:
        try:
            rows = conn.execute(text(
                "SELECT value, CAST(period_end AS text) pe FROM company_facts "
                "WHERE symbol=:s AND concept=:c AND fp='FY' AND value IS NOT NULL AND filed IS NOT NULL "
                "AND CAST(filed AS text) <= :a AND CAST(period_end AS text) <= :a "
                "ORDER BY period_end DESC, filed DESC"), {"s": sym.upper(), "c": concept, "a": anchor}).fetchall()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            rows = []
        seen, vals = set(), []
        for value, pe in rows:
            if pe in seen:
                continue
            seen.add(pe)
            try:
                vals.append(float(value))
            except (TypeError, ValueError):
                continue
            if len(vals) >= n:
                break
        if len(vals) >= min(n, 2):
            return vals
    return []


def forensic_score(conn, sym: str, anchor: str) -> float | None:
    """PIT accruals-quality score = -(NI - CFO)/avg_assets (LONG low-accrual, SHORT high-accrual). None if the
    facts are missing at the anchor. Never raises."""
    ni = _pit_fy_values(conn, sym, _NI, anchor, n=1)
    cfo = _pit_fy_values(conn, sym, _CFO, anchor, n=1)
    assets = _pit_fy_values(conn, sym, _ASSETS, anchor, n=2)
    if not ni or not cfo or len(assets) < 2:
        return None
    avg_assets = (assets[0] + assets[1]) / 2.0
    if avg_assets == 0:
        return None
    accruals_ratio = (ni[0] - cfo[0]) / avg_assets
    return -accruals_ratio


def forensic_scores(conn, anchor: str, syms) -> dict:
    out = {}
    for s in syms:
        v = forensic_score(conn, s, anchor)
        if v is not None:
            out[s] = v
    return out


def _rated_universe(conn) -> list:
    """Liquid cross-section to score: the sell-side-rated names (in sharadar for forward returns). Falls back to
    the company_facts universe."""
    try:
        rows = conn.execute(text("SELECT DISTINCT symbol FROM sell_side_ratings")).fetchall()
        u = [r[0] for r in rows]
        if len(u) >= 50:
            return u
    except Exception:
        conn.rollback()
    return [r[0] for r in conn.execute(text(
        "SELECT DISTINCT symbol FROM company_facts WHERE concept='Assets' AND fp='FY'")).fetchall()]


# ---------------------------------------------------------------------------
# Annual walk-forward backtest (2010+) + corr_to_SPY
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True, start_year: int = 2010, end_year: int = 2024,
             anchor_mmdd: str = "-06-30") -> dict:
    """Annual walk-forward (mirrors Sloan: rebalance mid-year after 10-Ks are filed, hold ~1y). Score accruals PIT
    at each June-30 anchor (facts filed <= anchor), realize the ~252d forward return (tercile L/S). Report IC, L/S
    Sharpe, corr_to_SPY. IN-SAMPLE, deterministic; NOT a performance claim. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = FORENSIC_HORIZON_DAYS
    anchors = [f"{y}{anchor_mmdd}" for y in range(start_year, end_year + 1)]
    ls_series, spy_series, ics, dates = [], [], [], []
    with get_engine().connect() as conn:
        universe = _rated_universe(conn)
        for a in anchors:
            scores = forensic_scores(conn, a, universe)
            if len(scores) < 20:
                continue
            rets = {}
            for sym in scores:
                fr = pa._fwd_return(conn, sym, a, h)
                if fr is not None:
                    rets[sym] = fr
            common = [s for s in scores if s in rets]
            if len(common) < 20:
                continue
            xs = [scores[s] for s in common]; ys = [rets[s] for s in common]
            ic = pa._spearman(pa._z(xs), ys)
            if ic is not None:
                ics.append(ic)
            order = sorted(range(len(common)), key=lambda j: xs[j]); k = max(1, len(common) // 3)
            ls_series.append(sum(ys[j] for j in order[-k:]) / k - sum(ys[j] for j in order[:k]) / k)
            spy_series.append(pa._fwd_return(conn, "SPY", a, h))
            dates.append(a[:4])
    if len(ls_series) < 5:
        return {"test": "forensic_pod", "ok": False, "error": "too_few_anchors", "n": len(ls_series)}
    ppy = 365.0 / h
    _, _, sh = _sharpe(ls_series, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(ls_series)
    aligned = [(ls_series[i], spy_series[i]) for i in range(len(ls_series)) if spy_series[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 5 else None
    return {"test": "forensic_pod", "ok": True, "n_anchors": len(ls_series),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": (round(sum(ics) / len(ics), 4) if ics else None),
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["DEEP + PIT (company_facts filed<=anchor, 2010+), ANNUAL rebalance (Sloan), ~252d hold.",
                        "EQUITY quality signal -> may be partly correlated to the equity book; pod_admission on "
                        "the measured corr decides (accruals is more orthogonal than rating-drift).",
                        "accruals_ratio only; Sloan operating-accruals + Beneish/Piotroski are refinements.",
                        "Small n (~15 annual anchors) -> underpowered; corr_to_SPY is the market-orthogonality proxy."]}


def persist_forensic_book(anchor: str | None = None, *, model_version: str | None = None,
                          book_type: str = "forensic_quality", region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the forensic accruals-quality book at `anchor`. DETERMINISTIC -> own
    model_version 'forensic_quality:v1'. Cross-sectional L/S over the rated universe. Write-once sealed. Never
    raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    model_version = model_version or FORENSIC_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            universe = _rated_universe(conn)
            scores = forensic_scores(conn, anchor, universe)
            if len(scores) < 8:
                return {"ok": False, "error": "too_few_active_names", "n": len(scores), "anchor": anchor}
            sectors = fl._fetch_sectors(conn, list(scores))
            try:
                adv = qc._adv(conn, anchor)
            except Exception:
                conn.rollback(); adv = {}
            prev = fl._prev_book(conn, anchor, model_version, book_type)
            weights = bc.book_weights(scores, sectors, adv=adv, prev=prev,
                                      book_type=book_kwargs.pop("shape", "ls"), **book_kwargs)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_forensic_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"FORENSIC POD: {o.get('error')} (n={o.get('n')})"
    return "\n".join([
        f"FORENSIC POD (accruals quality): anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_forensic_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
