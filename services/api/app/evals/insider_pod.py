# app/evals/insider_pod.py
"""INSIDER pod — cross-sectional net insider-buying (Form 4), L/S.

Corporate insiders (officers/directors/10%-owners) buying their own stock is a distinct information signal —
they trade on private knowledge of the business, orthogonal to price momentum and to accounting/sell-side
signals. DETERMINISTIC + PIT from `insider_transactions` (filed_at <= anchor = the day the Form 4 became
public). Form 4 has been electronic-mandatory since June 2003, so a historical crawl (scripts/
backfill_insider_form4.py) yields a clean backtest.

GATED ON THE BACKFILL: `insider_transactions` is EMPTY in prod until the Form-4 crawl runs (hours at SEC's
10 req/s). backtest()/persist gracefully report no-data until then.

SIGNAL (per anchor, PIT): net PURCHASE RATIO over a trailing window = (buy$ - sell$) / (buy$ + sell$), using
open-market P/S transactions with filed_at <= anchor and transaction_date in [anchor - window, anchor]. Scale-
free ([-1, 1]); positive = net buying (long), negative = net selling (short). Names with no insider activity
carry no signal.

Plugs into the pod harness: {symbol: score} -> book_construction.book_weights -> paper_book_positions
(book_type='insider_flow', own model_version 'insider_flow:v1') -> write-once sealed -> settle -> combined_book.
NEVER trades or moves money.

    python -m app.evals.insider_pod backtest    # deep walk-forward (needs the Form-4 backfill) + corr_to_SPY
    python -m app.evals.insider_pod snapshot      # persist + seal today's insider book (free, reads insider_transactions)
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from sqlalchemy import text

log = logging.getLogger(__name__)

INSIDER_MODEL_VERSION = "insider_flow:v1"

# POWERED VERDICT (E7/10x-plan 1C, 2026-07-27): NOT a false-null — a genuine non-stationary NULL. After the durable
# --skip-covered crawl deepened coverage to 66+ names pre-2010 (180 names / 113k rows, 2008+), the powered quarterly
# test (76 anchors, 2008-2026, 90d) shows mean_IC 0.0006, L/S Sharpe -0.06 (~zero) and SIGN-FLIPS across halves:
# H1(08-17) +0.255 -> H2(17-27) -0.391. Orthogonal (corr_to_SPY -0.086) but NO stationary edge = textbook
# post-publication decay/reversal of the Cohen-Malloy-Pomorski insider anomaly (arbitraged away after ~2017, and
# weakest in our rated large/mid-cap universe). NOT admittable. The crawl data is a permanent reusable asset.

INSIDER_HORIZON_DAYS = 90
WINDOW_DAYS = 180        # trailing window over which insider buying is accumulated
MIN_DOLLAR = 1e4         # ignore trivial transactions


def insider_score(conn, sym: str, anchor: str, *, window_days: int = WINDOW_DAYS) -> float | None:
    """PIT net purchase ratio (buy$ - sell$)/(buy$ + sell$) over [anchor - window, anchor], from open-market P/S
    Form-4 transactions with filed_at <= anchor. None if no qualifying activity. Never raises."""
    lo = (date.fromisoformat(anchor) - timedelta(days=window_days)).isoformat()
    try:
        rows = conn.execute(text(
            "SELECT transaction_type, value_usd FROM insider_transactions "
            "WHERE symbol=:s AND transaction_type IN ('P','S') AND value_usd IS NOT NULL "
            "AND transaction_date >= :lo AND transaction_date <= :a "
            "AND (filed_at IS NULL OR CAST(filed_at AS text) <= :a)"),
            {"s": sym.upper(), "lo": lo, "a": anchor}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    buy = sum(float(v) for tt, v in rows if tt == "P" and v and float(v) >= MIN_DOLLAR)
    sell = sum(float(v) for tt, v in rows if tt == "S" and v and float(v) >= MIN_DOLLAR)
    denom = buy + sell
    if denom < MIN_DOLLAR:
        return None
    return (buy - sell) / denom


def insider_scores(conn, anchor: str, syms, **kw) -> dict:
    out = {}
    for s in syms:
        v = insider_score(conn, s, anchor, **kw)
        if v is not None:
            out[s] = v
    return out


def _universe(conn) -> list:
    try:
        rows = conn.execute(text("SELECT DISTINCT symbol FROM insider_transactions")).fetchall()
        return [r[0] for r in rows]
    except Exception:
        conn.rollback()
        return []


# ---------------------------------------------------------------------------
# Deep walk-forward backtest (gated on the Form-4 backfill) + corr_to_SPY
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True, start_year: int = 2004, end_year: int = 2024,
             anchor_mmdd: str = "-06-30") -> dict:
    """Annual walk-forward: score net insider buying PIT, realize the ~90d forward return (tercile L/S). Reports
    IC, L/S Sharpe, corr_to_SPY. GATED: returns no_insider_data until the Form-4 crawl has populated
    insider_transactions. IN-SAMPLE, deterministic; NOT a performance claim. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from . import forward_ledger as fl
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = INSIDER_HORIZON_DAYS
    with get_engine().connect() as conn:
        universe = _universe(conn)
        if len(universe) < 20:
            return {"test": "insider_pod", "ok": False, "error": "no_insider_data",
                    "hint": "run scripts/backfill_insider_form4.py", "n_universe": len(universe)}
        anchors = [f"{y}{anchor_mmdd}" for y in range(start_year, end_year + 1)]
        ls_series, spy_series, ics, dates = [], [], [], []
        for a in anchors:
            scores = insider_scores(conn, a, universe)
            if len(scores) < 15:
                continue
            rets = pa._batch_fwd_returns(conn, list(scores), a, h)   # 2 queries vs 2N
            common = [s for s in scores if s in rets]
            if len(common) < 15:
                continue
            xs = [scores[s] for s in common]; ys = [rets[s] for s in common]
            ic = pa._spearman(pa._z(xs), ys)
            if ic is not None:
                ics.append(ic)
            order = sorted(range(len(common)), key=lambda j: xs[j]); k = max(1, len(common) // 3)
            ls_series.append(sum(ys[j] for j in order[-k:]) / k - sum(ys[j] for j in order[:k]) / k)
            spy_series.append(fl._fwd_return_any(conn, "SPY", a, h))   # SPY is an ETF -> market_price_daily
            dates.append(a[:4])
    if len(ls_series) < 4:
        return {"test": "insider_pod", "ok": False, "error": "too_few_anchors", "n": len(ls_series)}
    ppy = 365.0 / h
    _, _, sh = _sharpe(ls_series, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(ls_series)
    aligned = [(ls_series[i], spy_series[i]) for i in range(len(ls_series)) if spy_series[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 4 else None
    return {"test": "insider_pod", "ok": True, "n_anchors": len(ls_series),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": (round(sum(ics) / len(ics), 4) if ics else None),
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["DEEP + PIT (Form-4 filed<=anchor) — GATED on the backfill crawl.",
                        "Distinct information signal -> more likely orthogonal than rating-drift/forensic; "
                        "pod_admission on the measured corr decides.",
                        "Net purchase ratio only; role-weighting (officer > 10%-owner) + cluster buys are refinements."]}


def persist_insider_book(anchor: str | None = None, *, model_version: str | None = None,
                         book_type: str = "insider_flow", region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the insider book at `anchor`. DETERMINISTIC -> own model_version
    'insider_flow:v1'. GATED on the Form-4 backfill. Write-once sealed. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    model_version = model_version or INSIDER_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            universe = _universe(conn)
            scores = insider_scores(conn, anchor, universe)
            if len(scores) < 8:
                return {"ok": False, "error": "too_few_active_names", "n": len(scores), "anchor": anchor,
                        "hint": "run scripts/backfill_insider_form4.py"}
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
        log.warning("persist_insider_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"INSIDER POD: {o.get('error')} ({o.get('hint','')})"
    return "\n".join([
        f"INSIDER POD (net buying): anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_insider_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
