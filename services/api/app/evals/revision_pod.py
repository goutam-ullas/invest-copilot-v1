# app/evals/revision_pod.py
"""ANALYST-REVISION pod — cross-sectional RATING-MIX DRIFT (sell-side recommendation momentum).

A distinct sell-side-attention inefficiency: when analysts migrate a name's rating mix toward buy (upgrades),
it tends to drift up over the following weeks; toward sell, down. Empirically incremental to price momentum (it
is an INFORMATION-flow signal, not a price signal). DETERMINISTIC + PIT from the dated `sell_side_ratings` panel
(source fmp_backfill_v1: 91 monthly snapshots 2018-12..2026, ~593 names) — so a historical backfill IS a clean
backtest, at the signal's natural ~90d drift horizon (NOT the 365d easy_games grid — that horizon mismatch is
what washed out the PEAD pod).

HONEST PRIOR: this is an EQUITY cross-sectional selection signal (like the ensemble seats), so it may be
POSITIVELY correlated to the equity book rather than orthogonal — i.e. it may be a better SEAT than a PoD. Its
admission to the combined book is decided by pod_admission on the measured correlation, not assumed. Do NOT use
`estimate_revisions` (its revision_date is the INGEST date -> forward-only, no dated history).

SIGNAL (per anchor month, PIT): buy_share_drift = buy_share(latest snapshot <= anchor) - buy_share(latest
snapshot <= anchor - lookback), where buy_share = (strong_buy + buy) / total_analysts. Positive = upgrades
(long), negative = downgrades (short). Names without two snapshots or with too few analysts carry no signal.

Plugs into the pod harness: {symbol: score} -> book_construction.book_weights -> paper_book_positions
(book_type='rating_drift', own model_version 'rating_drift:v1') -> write-once sealed -> settle ~90d ->
combined_book. NEVER trades or moves money.

    python -m app.evals.revision_pod backtest    # deep monthly walk-forward (2019+) + corr_to_SPY
    python -m app.evals.revision_pod snapshot      # persist + seal today's rating-drift book (free)
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

REVISION_MODEL_VERSION = "rating_drift:v1"
REVISION_HORIZON_DAYS = 90
LOOKBACK_MONTHS = 3        # drift window (analyst-revision momentum resolves over a quarter)
MIN_ANALYSTS = 3
RATING_SOURCE = "fmp_backfill_v1"


def _buy_share(strong_buy, buy, hold, sell, strong_sell) -> float | None:
    tot = sum(float(x or 0) for x in (strong_buy, buy, hold, sell, strong_sell))
    if tot < MIN_ANALYSTS:
        return None
    return (float(strong_buy or 0) + float(buy or 0)) / tot


def _prev_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m -= 1
        if m == 0:
            m = 12; y -= 1
    return f"{y}-{m:02d}"


def _load_rating_panel(conn, *, source: str = RATING_SOURCE) -> dict:
    """{symbol: {ym: buy_share}} from the dated sell_side_ratings panel (one snapshot per month per symbol)."""
    rows = conn.execute(text(
        "SELECT symbol, substr(CAST(run_ts AS text),1,7) ym, strong_buy_count, buy_count, hold_count, "
        "sell_count, strong_sell_count FROM sell_side_ratings WHERE source=:src AND run_ts IS NOT NULL "
        "ORDER BY symbol, run_ts"), {"src": source}).fetchall()
    panel: dict = defaultdict(dict)
    for sym, ym, sb, b, h, s, ss in rows:
        bs = _buy_share(sb, b, h, s, ss)
        if bs is not None:
            panel[sym][ym] = bs
    return panel


def _latest_le(series: dict, ym: str):
    """Most-recent value at month <= ym (values are keyed by 'YYYY-MM'). None if none."""
    cand = [m for m in series if m <= ym]
    if not cand:
        return None
    return series[max(cand)]


def revision_score(panel_sym: dict, ym: str, *, lookback_months: int = LOOKBACK_MONTHS) -> float | None:
    """buy_share drift for one symbol at month `ym`: latest buy_share <= ym minus latest buy_share <=
    (ym - lookback). PIT. None if either endpoint missing."""
    now = _latest_le(panel_sym, ym)
    prev = _latest_le(panel_sym, _prev_ym(ym, lookback_months))
    if now is None or prev is None:
        return None
    return now - prev


def revision_scores(panel: dict, ym: str, **kw) -> dict:
    """Cross-section {symbol: drift} at month `ym` (drops names without two snapshots)."""
    out = {}
    for sym, series in panel.items():
        v = revision_score(series, ym, **kw)
        if v is not None:
            out[sym] = v
    return out


# ---------------------------------------------------------------------------
# Deep monthly walk-forward backtest (2019+) + corr_to_SPY
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward on the dated rating panel: score buy_share-drift at month t (data <= t), realize
    the ~90d forward return (tercile L/S), string the returns. Report IC, L/S Sharpe, and corr_to_SPY (market
    orthogonality) + corr to a broad-equity proxy. IN-SAMPLE, deterministic; NOT a performance claim. The pod-
    relevant question is whether it is ORTHOGONAL to equity (likely only partly — it is an equity selection
    signal). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = REVISION_HORIZON_DAYS
    with get_engine().connect() as conn:
        panel = _load_rating_panel(conn)
        months = sorted({m for sym in panel for m in panel[sym]})
        # SPY monthly ~90d forward returns for the market-orthogonality number
        from app.engines.macro_regime_outcomes import _monthly_closes_from_history
        spy_rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol='SPY' "
                                     "AND region='us' AND close IS NOT NULL ORDER BY ts")).fetchall()
        spy_close = _monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in spy_rows])
        ic_pairs_all, ls_series, spy_series, dates = [], [], [], []
        # walk-forward: score at t, realize t -> t+~90d (3 months)
        for i in range(LOOKBACK_MONTHS, len(months) - 3):
            t = months[i]
            scores = revision_scores(panel, t)
            if len(scores) < 12:
                continue
            anchor = f"{t}-28"
            rets = {}
            for sym, sc in scores.items():
                fr = pa._fwd_return(conn, sym, anchor, h)
                if fr is not None:
                    rets[sym] = fr
            common = [s for s in scores if s in rets]
            if len(common) < 12:
                continue
            xs = [scores[s] for s in common]; ys = [rets[s] for s in common]
            ic = pa._spearman(pa._z(xs), ys)
            if ic is not None:
                ic_pairs_all.append(ic)
            order = sorted(range(len(common)), key=lambda j: xs[j]); k = max(1, len(common) // 3)
            ls = sum(ys[j] for j in order[-k:]) / k - sum(ys[j] for j in order[:k]) / k
            ls_series.append(ls)
            # SPY 90d forward from t
            tp3 = t
            for _ in range(3):
                tp3 = _next_ym(tp3)
            spy_fr = (spy_close[tp3] / spy_close[t] - 1.0) if (t in spy_close and tp3 in spy_close) else None
            spy_series.append(spy_fr)
            dates.append(t)
    if len(ls_series) < 6:
        return {"test": "revision_pod", "ok": False, "error": "too_few_anchors", "n": len(ls_series)}
    ppy = 365.0 / h
    mean_ic = sum(ic_pairs_all) / len(ic_pairs_all) if ic_pairs_all else None
    _, _, sh = _sharpe(ls_series, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(ls_series)
    aligned = [(ls_series[i], spy_series[i]) for i in range(len(ls_series)) if spy_series[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "revision_pod", "ok": True, "n_anchors": len(ls_series),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": (round(mean_ic, 4) if mean_ic is not None else None),
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["DEEP + PIT (dated sell_side_ratings 2019+), monthly walk-forward, ~90d hold.",
                        "EQUITY selection signal -> likely PARTLY correlated to the equity book (may be a better "
                        "SEAT than a pod); pod_admission on the measured corr decides.",
                        "buy_share drift only; consensus_rating drift + SUE-style normalization are refinements.",
                        "corr_to_SPY is the market-orthogonality proxy (a direct corr to the equity ENSEMBLE would "
                        "need the same grid; this deep panel is the powered standalone read)."]}


def _next_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m += 1
        if m == 13:
            m = 1; y += 1
    return f"{y}-{m:02d}"


def persist_revision_book(anchor: str | None = None, *, model_version: str | None = None,
                          book_type: str = "rating_drift", region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the rating-drift book at `anchor` (uses the anchor's month). DETERMINISTIC ->
    own model_version 'rating_drift:v1'. Cross-sectional L/S over the rated universe. Write-once sealed. Settled
    ~90d. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    model_version = model_version or REVISION_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            panel = _load_rating_panel(conn)
            scores = revision_scores(panel, ym)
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
        log.warning("persist_revision_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"REVISION POD: {o.get('error')} (n={o.get('n')})"
    return "\n".join([
        f"REVISION POD (rating-mix drift): anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_revision_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
