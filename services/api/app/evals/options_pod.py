# app/evals/options_pod.py
"""OPTIONS-POSITIONING pod — cross-sectional put/call flow, the frontier orthogonal axis.

A genuinely DIFFERENT information source: options POSITIONING (who is buying puts vs calls), not price, not
fundamentals, not analyst attention. High prior orthogonality to the equity ensemble because it is a flow/
sentiment signal — but that is measured, not assumed (the corr-to-ensemble gate decides, like every pod).

Reads `options_day_signals` (per-underlying daily put/call VOLUME from the Polygon OPRA flat-file ingest,
`options_flatfile.py`; entitlement window ~2024-08+, so the backtest is SHORT + accumulating). Signal per
(underlying, month): put/call ratio = Σput_vol / Σcall_vol over the month. Cross-sectional read: the book LONGS
CALL-HEAVY names (low put/call = bullish institutional flow) and SHORTS put-heavy — the backtest reports the IC
sign honestly (if the contrarian direction wins instead, flip in v2). An options/stock volume ratio (activity
intensity) is a documented add-on once equity volume is joined.

Plugs into the pod harness: {symbol: score} -> book_construction.book_weights -> paper_book_positions
(book_type='options_flow', model_version 'options_flow:v1') -> sealed -> combined_book. NEVER trades.

RESULT (2026-07-26, panel 2024-08..2026-07, 496 days / 7,724 underlyings / 2.15M rows): the FRONTIER axis
DELIVERED ON ORTHOGONALITY but is not a clean admit yet.
  * corr-to-ENSEMBLE = 0.105 (via pod_orthogonality on the easy_games grid) -> GENUINELY ORTHOGONAL to the equity
    engine — the FIRST equity-universe signal that is (rating_drift was +0.635, forensic -0.60). Positioning is
    real different information.
  * Broad-universe (top-750 liquid) tercile Sharpe 1.57, mean-IC 0.017 (long call-heavy = flow-following wins in
    sample) — BUT corr_to_SPY +0.47 (the raw book carries market beta) and the mid-cap-ensemble-subset alpha is
    weak (0.098). Data is THIN (2yr / 22 anchors) -> underpowered, ACCUMULATES forward.
  -> SEALED as a market-neutral forward track (750 names, net 0, @2026-07-22 digest 8ab9523f) so the accruing
     panel + ledger arbitrate. NOT yet in default_multistrat_specs — admission needs the beta-neutral edge to
     hold on the broad universe + more data. The most promising equity-universe candidate to date.

    python -m app.evals.options_pod backtest    # monthly walk-forward (2024-08+) + IC + corr_to_SPY
    python -m app.evals.options_pod snapshot      # persist + seal today's options-flow book
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date

from sqlalchemy import text

log = logging.getLogger(__name__)

OPTIONS_MODEL_VERSION = "options_flow:v1"
OPTIONS_HORIZON_DAYS = 63          # ~1 quarter; positioning flow is a medium-term signal
MIN_MONTH_VOLUME = 500             # ignore illiquid-options underlyings
MAX_UNIVERSE = 750                 # keep the top-N by options volume each month (the liquid, tradeable names)
MIN_NAMES = 20


def _next_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m += 1
        if m == 13:
            m = 1; y += 1
    return f"{y}-{m:02d}"


_PANEL_CACHE: dict = {}


def _load_pc_panel(conn, *, use_cache: bool = True) -> dict:
    """{ym: {underlying: put_call_ratio}} — monthly put/call from options_day_signals (Σ over the month's days).
    Names with < MIN_MONTH_VOLUME total contracts that month are dropped (illiquid options). CACHED at module
    level (the panel is static within a run; a full re-query of the ~2M-row GROUP BY per anchor was the
    bottleneck). Never raises."""
    if use_cache and _PANEL_CACHE.get("panel") is not None:
        return _PANEL_CACHE["panel"]
    try:
        rows = conn.execute(text(
            "SELECT substr(CAST(ts AS text),1,7) ym, underlying, SUM(call_volume) c, SUM(put_volume) p "
            "FROM options_day_signals GROUP BY 1, 2")).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    by_month: dict = defaultdict(list)
    for ym, und, c, p in rows:
        c = float(c or 0); p = float(p or 0)
        if c + p < MIN_MONTH_VOLUME or c <= 0:
            continue
        by_month[ym].append((und, p / c, c + p))     # (underlying, put/call, total_volume)
    panel: dict = {}
    for ym, items in by_month.items():
        items.sort(key=lambda x: x[2], reverse=True)  # keep the most-liquid MAX_UNIVERSE names (tradeable)
        panel[ym] = {und: pc for und, pc, _v in items[:MAX_UNIVERSE]}
    _PANEL_CACHE["panel"] = panel
    return panel


def options_scores(conn, anchor: str, syms=None) -> dict:
    """{symbol: score} at `anchor` — score = -z(put/call ratio) so CALL-heavy (bullish flow) ranks HIGH. Optional
    `syms` filter (else all underlyings with a signal that month). PIT: uses the month's completed flow. Never
    raises."""
    ym = str(anchor)[:7]
    panel = _load_pc_panel(conn)
    row = panel.get(ym) or (panel.get(max((m for m in panel if m <= ym), default="")) or {})
    if syms is not None:
        row = {s: v for s, v in row.items() if s in set(syms)}
    if len(row) < 3:
        return {}
    vals = list(row.values())
    mu = sum(vals) / len(vals)
    sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
    return {s: -((v - mu) / sd) for s, v in row.items()}      # -z: low put/call -> high score (long)


def backtest(*, use_db: bool = True) -> dict:
    """Monthly walk-forward on the options-flow panel: score at month t, realize ~63d forward return (tercile
    L/S), string returns. Report IC (signed), L/S Sharpe, corr_to_SPY. SHORT window (2024-08+) -> underpowered;
    the orthogonality (corr-to-ensemble) is the point, not a deep Sharpe. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from . import alpha_phase_a as pa
    from . import forward_ledger as fl
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .combined_book import _pearson
    from ..db import get_engine
    h = OPTIONS_HORIZON_DAYS
    with get_engine().connect() as conn:
        panel = _load_pc_panel(conn)
        if not panel:
            return {"test": "options_pod", "ok": False, "error": "no_options_data",
                    "hint": "run options_flatfile ingestion first"}
        months = sorted(panel)
        ls, spy_s, ics, dates = [], [], [], []
        for t in months[:-1]:
            scores = options_scores(conn, f"{t}-15")
            if len(scores) < MIN_NAMES:
                continue
            anchor = f"{t}-15"
            rets = pa._batch_fwd_returns(conn, list(scores), anchor, h)
            common = [s for s in scores if s in rets]
            if len(common) < MIN_NAMES:
                continue
            xs = [scores[s] for s in common]; ys = [rets[s] for s in common]
            ic = pa._spearman(pa._z(xs), ys)
            if ic is not None:
                ics.append(ic)
            order = sorted(range(len(common)), key=lambda j: xs[j]); k = max(1, len(common) // 3)
            ls.append(sum(ys[j] for j in order[-k:]) / k - sum(ys[j] for j in order[:k]) / k)
            spy_s.append(fl._fwd_return_any(conn, "SPY", anchor, h)); dates.append(t)
    if len(ls) < 4:
        return {"test": "options_pod", "ok": False, "error": "too_few_anchors", "n": len(ls)}
    ppy = 365.0 / h
    _, _, sh = _sharpe(ls, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(ls)
    aligned = [(ls[i], spy_s[i]) for i in range(len(ls)) if spy_s[i] is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 4 else None
    return {"test": "options_pod", "ok": True, "n_anchors": len(ls),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "mean_ic": (round(sum(ics) / len(ics), 4) if ics else None),
            "ls_sharpe": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "caveats": ["SHORT window (2024-08+, ~2yr entitlement) -> underpowered; accumulates forward.",
                        "Signal = -z(put/call) (long call-heavy). IC sign tells if flow-following or contrarian "
                        "is right; flip in v2 if contrarian.",
                        "Equity-universe signal -> the corr-to-ensemble gate (pod_orthogonality) decides if the "
                        "POSITIONING information is actually orthogonal to the price/fundamental ensemble."]}


def persist_options_book(anchor: str | None = None, *, model_version: str | None = None,
                         book_type: str = "options_flow", region: str = "us", **book_kwargs) -> dict:
    """FREE. Build + persist + SEAL the options-flow book at `anchor`. Cross-sectional L/S over the liquid-options
    universe. Never raises."""
    from . import forward_ledger as fl
    from . import book_construction as bc
    from . import qv_capacity as qc
    model_version = model_version or OPTIONS_MODEL_VERSION
    anchor = anchor or date.today().isoformat()
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            scores = options_scores(conn, anchor)
            if len(scores) < 8:
                return {"ok": False, "error": "too_few_names", "n": len(scores), "anchor": anchor,
                        "hint": "run options_flatfile ingestion first"}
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
        log.warning("persist_options_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_active": len(scores), "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"OPTIONS POD: {o.get('error')} ({o.get('hint','')})"
    return "\n".join([
        f"OPTIONS-FLOW POD (put/call): anchors={o['n_anchors']} span={o['span']}",
        f"  mean_IC={o['mean_ic']} L/S Sharpe={o['ls_sharpe']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_options_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
