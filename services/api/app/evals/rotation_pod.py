# app/evals/rotation_pod.py
"""MACRO / SECTOR-ROTATION pod — a cross-sector L/S book of the 11 sector SPDR ETFs.

The FIRST pod trading a genuinely DIFFERENT instrument set (sector ETFs, not single names), so it can actually be
DECORRELATED from the equity book — the crisis-hedge diversifier the multi-strat program needs. Honest prior: the
research already found sector rotation WEAK STANDALONE (~0.18 Sharpe), a COVID/crisis hedge, GFC-fragile without a
credit-crisis guard. So this pod's value is DIVERSIFICATION, not standalone alpha — its admission to the combined
book is judged on correlation/crisis-hedge, not Sharpe.

DETERMINISTIC + PIT + DEEP (survivorship-free — ETFs don't delist): no LLM firewall, and the backtest runs on
1998-2026 monthly sector-ETF returns (a powered, multi-regime panel — unlike the data-starved event pod).

SIGNAL (per anchor month, equal-weight 1/N — no fitting): z(sector 12m momentum) + z(regime-conditional base
rate). Both PIT:
  - momentum      = trailing 12m ETF total return (uses only past prices).
  - regime base rate = walk-forward trailing mean monthly ETF return conditional on the SAME coarse macro regime,
    over months BEFORE the anchor (the "which sectors pay in this regime" tilt, computed PIT from the ETF returns
    + a PIT regime derived from deep stored macro_fred_series via regime_qv_engine._regime_state).
CREDIT-CRISIS GUARD: the book goes FLAT (cash) when the credit-spread z blows out persistently (the GFC fix).

Plugs into the pod harness: {ETF: weight} -> paper_book_positions (book_type='macro_rotation', own deterministic
model_version 'macro_rotation:v1') -> write-once sealed -> settle at ~90d -> combined_book. Cross-sector L/S is
built directly (long top-3 / short bottom-3 ETFs, gross 1 / net 0) — NOT book_construction (whose sector-neutral
name logic is meaningless for 11 sector ETFs). NEVER trades or moves money.

    python -m app.evals.rotation_pod backtest     # deep 1998-2026 walk-forward + per-regime + net-of-cost
    python -m app.evals.rotation_pod corr          # correlation of the pod's returns to the equity ensemble book
    python -m app.evals.rotation_pod snapshot        # persist + seal today's rotation book (free)
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict

from sqlalchemy import text

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

ROTATION_MODEL_VERSION = "macro_rotation:v1"   # DETERMINISTIC pod -> its own arm, not the LLM arms
ROTATION_HORIZON_DAYS = 90
MOM_LOOKBACK_M = 12
TOP_K = 3
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("macro_rotation")   # etf_sector


def _prev_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m -= 1
        if m == 0:
            m = 12; y -= 1
    return f"{y}-{m:02d}"


def _next_ym(ym: str, n: int = 1) -> str:
    y, m = (int(x) for x in ym.split("-"))
    for _ in range(n):
        m += 1
        if m == 13:
            m = 1; y += 1
    return f"{y}-{m:02d}"


def _load_etf_monthly_returns(conn):
    """{etf: {'YYYY-MM': monthly_return}} for the 11 sector SPDRs, from market_price_daily (deep to 1998)."""
    from app.engines.macro_regime_outcomes import (_SECTOR_ETFS, _monthly_closes_from_history,
                                                   _monthly_returns_from_closes)
    out = {}
    sector_of = {}
    for sector, etf in _SECTOR_ETFS.items():
        rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND close_tr IS NOT NULL "
                                 "ORDER BY ts"), {"s": etf}).fetchall()
        hist = [{"ts": str(r[0]), "close": r[1]} for r in rows]
        closes = _monthly_closes_from_history(hist)
        out[etf] = _monthly_returns_from_closes(closes)
        sector_of[etf] = sector
    return out, sector_of


def _regime_labels(conn, months) -> dict:
    """Coarse PIT macro regime per month, derived from the DEEP stored macro_fred_series via
    regime_qv_engine._regime_state (credit-z / vol / curve / growth, all trailing/level-based -> PIT). Buckets:
    'risk_off' (crisis or elevated credit), 'trending' (calm/low-vol), 'neutral'. Also returns the crisis set."""
    from .regime_qv_engine import _regime_state
    anchors = [f"{ym}-28" for ym in months]
    st = _regime_state(conn, anchors)
    labels, crisis = {}, set()
    for ym in months:
        s = st.get(f"{ym}-28", {})
        cz = s.get("credit_z")
        if s.get("crisis"):
            crisis.add(ym); labels[ym] = "risk_off"
        elif cz is not None and cz > 0.5:
            labels[ym] = "risk_off"
        elif s.get("trending"):
            labels[ym] = "trending"
        else:
            labels[ym] = "neutral"
    return labels, crisis


def _z(d: dict) -> dict:
    vals = [v for v in d.values() if v is not None]
    if len(vals) < 3:
        return {k: 0.0 for k in d}
    mu = sum(vals) / len(vals); sd = (sum((x - mu) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
    return {k: ((v - mu) / sd if v is not None else 0.0) for k, v in d.items()}


def sector_scores(ym: str, mret: dict, sector_of: dict, labels: dict, *, mom_m: int = MOM_LOOKBACK_M) -> dict:
    """PIT {etf: score} at month `ym` = equal-weight z(12m momentum) + z(regime-conditional base rate). Only ETFs
    with enough history are scored. All inputs use months <= ym (base rate strictly < ym)."""
    etfs = [e for e in mret if _prev_ym(ym, 1) in mret[e]]     # traded (has a recent return)
    if len(etfs) < 2 * TOP_K:
        return {}
    reg = labels.get(ym)
    mom, base = {}, {}
    for e in etfs:
        # 12m trailing momentum (compound), months ym-mom_m .. ym-1
        acc, k = 1.0, 0
        for i in range(1, mom_m + 1):
            r = mret[e].get(_prev_ym(ym, i))
            if r is not None:
                acc *= (1.0 + r); k += 1
        mom[e] = (acc - 1.0) if k >= mom_m // 2 else None
        # regime-conditional base rate: mean monthly return in the SAME regime over months STRICTLY before ym
        same = [r for m, r in mret[e].items() if m < ym and labels.get(m) == reg]
        base[e] = (sum(same) / len(same)) if len(same) >= 6 else None
    zm, zb = _z(mom), _z(base)
    return {e: (zm[e] + zb[e]) / 2.0 for e in etfs}


def _rotation_weights(scores: dict, *, top_k: int = TOP_K) -> dict:
    """Cross-sector L/S: long the top-k ETFs / short the bottom-k, equal-weight each leg (gross 1, net 0)."""
    if len(scores) < 2 * top_k:
        return {}
    ranked = sorted(scores, key=lambda e: scores[e])
    longs, shorts = ranked[-top_k:], ranked[:top_k]
    w = {}
    for e in longs:
        w[e] = 0.5 / top_k
    for e in shorts:
        w[e] = -0.5 / top_k
    return w


# ---------------------------------------------------------------------------
# Deep backtest (1998-2026 monthly walk-forward) + per-regime + net-of-cost
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: rank sectors by the PIT signal at month t (data <= t), hold the L/S ETF book
    for month t+1, string the returns. Report Sharpe/maxDD, per-NAMED-regime (GFC/COVID/inflation = the hedge
    test), and net-of-cost. Deterministic + PIT + survivorship-free (ETFs). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    with get_engine().connect() as conn:
        mret, sector_of = _load_etf_monthly_returns(conn)
        all_months = sorted({m for e in mret for m in mret[e]})
        labels, crisis = _regime_labels(conn, all_months)
        # SPY monthly returns for the market-decorrelation number (the deep, powered pod-admission input)
        from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
        spy_rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol='SPY' "
                                     "AND close_tr IS NOT NULL ORDER BY ts")).fetchall()
        spy_ret = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))
    # walk-forward: score at t, realize t+1
    gross, net, turns, prev = [], [], [], {}
    reg_ret = defaultdict(list)
    dates = []
    for i in range(MOM_LOOKBACK_M + 6, len(all_months) - 1):
        t = all_months[i]; nxt = all_months[i + 1]
        if t in crisis:                                        # credit-crisis guard -> flat book
            w = {}
        else:
            w = _rotation_weights(sector_scores(t, mret, sector_of, labels))
        r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None} for reg, v in reg_ret.items()}
    # market decorrelation (deep, powered): Pearson corr of the pod's net monthly returns to SPY's
    from .combined_book import _pearson
    aligned = [(net[i], spy_ret.get(dates[i])) for i in range(len(net)) if spy_ret.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "rotation_pod", "n_months": len(net), "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "crisis_months": len(crisis), "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["DEEP + PIT + survivorship-free (ETFs), but sector rotation is a KNOWN-WEAK signal "
                        "(~0.18 prior) — value is DIVERSIFICATION not standalone alpha.",
                        "Monthly rebalance, 1-month hold; net of 10bps x turnover.",
                        "Regime-base-rate uses a coarse 3-bucket PIT regime; the crisis guard fires on persistent "
                        "credit-spread blowouts (GFC), flat book then."]}


def persist_rotation_book(anchor: str | None = None, *, model_version: str = ROTATION_MODEL_VERSION,
                          book_type: str = "macro_rotation", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the sector-rotation ETF book at `anchor` (uses the anchor's month). DETERMINISTIC
    -> own model_version 'macro_rotation:v1'. Cross-sector L/S of the SPDRs. In a credit crisis the book is FLAT
    (no positions persisted — cash that month). Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            mret, sector_of = _load_etf_monthly_returns(conn)
            months = sorted({m for e in mret for m in mret[e] if m <= ym})
            labels, crisis = _regime_labels(conn, months)
            if ym in crisis:
                return {"ok": True, "anchor": anchor, "flat": True, "reason": "credit_crisis_guard",
                        "model_version": model_version, "n_positions": 0}
            scores = sector_scores(ym, mret, sector_of, labels)
            weights = _rotation_weights(scores)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {etf: sector_of.get(etf) for etf in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_rotation_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def rotation_return_series(anchors, *, horizon_months: int = 12) -> dict:
    """{anchor: realized return} — build the rotation book at each anchor's MONTH, hold `horizon_months`, realize
    the ETF-book return over the hold. Used to place the rotation hedge on the equity book's (365d) grid for the
    cross-pod diversification analysis. Crisis-month anchors -> 0.0 (flat/cash). Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out = {}
    try:
        with get_engine().connect() as conn:
            mret, sector_of = _load_etf_monthly_returns(conn)
            months = sorted({m for e in mret for m in mret[e]})
            labels, crisis = _regime_labels(conn, months)
    except Exception as e:
        log.warning("rotation_return_series failed: %s", e)
        return {}
    for anchor in anchors:
        ym = str(anchor)[:7]
        if ym in crisis:
            out[anchor] = 0.0
            continue
        w = _rotation_weights(sector_scores(ym, mret, sector_of, labels))
        if not w:
            continue
        r = 0.0
        for e, wt in w.items():
            acc, k = 1.0, 0
            for i in range(1, horizon_months + 1):
                mr = mret[e].get(_next_ym(ym, i))
                if mr is not None:
                    acc *= (1.0 + mr); k += 1
            r += wt * ((acc - 1.0) if k > 0 else 0.0)
        out[anchor] = r
    return out


def net_return_series() -> dict:
    """{ 'YYYY-MM': net monthly return } of the deterministic rotation backtest (same walk-forward as backtest()),
    for PIT trailing-vol estimation in the combined risk-allocation layer. Deterministic + PIT. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            mret, sector_of = _load_etf_monthly_returns(conn)
            all_months = sorted({m for e in mret for m in mret[e]})
            labels, crisis = _regime_labels(conn, all_months)
        prev: dict = {}
        for i in range(MOM_LOOKBACK_M + 6, len(all_months) - 1):
            t = all_months[i]; nxt = all_months[i + 1]
            w = {} if t in crisis else _rotation_weights(sector_scores(t, mret, sector_of, labels))
            r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn
            prev = w
    except Exception as e:
        log.warning("rotation net_return_series failed: %s", e)
        return {}
    return out


def _summary(o) -> str:
    L = [f"ROTATION POD (sector-ETF L/S): months={o['n_months']} span={o['span']} crisis_flat={o['crisis_months']}",
         f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
         f"calmar={o['calmar']} turnover={o['avg_turnover']} | corr_to_SPY={o.get('corr_to_spy')}",
         "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items())]
    L += ["  " + c for c in o["caveats"]]
    return "\n".join(L)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_rotation_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
