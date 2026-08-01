# app/evals/futures_pod.py
"""CROSS-ASSET FUTURES TSMOM pod — managed-futures trend on REAL front-month continuous contracts.

E7/10x-plan 2A. The world-class-desk playbook flagged the managed-futures family as a top crisis-diversifier; the
report priced Norgate (~$270/yr) as the "highest orthogonality-per-dollar" unlock. It turned out to be FREE:
yfinance carries deep (2005+) front-month continuous futures across every asset class. Backfilled 14 contracts
(`scripts/backfill_futures.py`) into market_price_daily as '@SYM': energy CL/NG, metals GC/SI/HG, ags ZC, rates
ZT/ZN/ZB (2y/10y/30y), FX 6E/6J/6B, equity-index ES/NQ.

SIGNAL (per market, per month, PIT): time-series momentum = sign of the trailing 12-1-month return, inverse-
trailing-vol sized, net-exposure allowed (per-market/directional — the demean lesson). Held one month.

RESULT (2026-07-27, 245 months 2005-2026): Sharpe **0.332**, corr_to_SPY **−0.02** (orthogonal crisis-diversifier).
BUT corr **0.62** to the existing ETF `trend_tsmom` sleeve → this is NOT a new decorrelated book; it is the SAME
trend family on FAR BETTER INSTRUMENTS. The existing ETF trend pod scores only ~0.02 (ETF expense drag + tracking
error + a thin ETF set); the futures version is **16× the standalone Sharpe** on real contracts with the same
crisis-hedge property. => an UPGRADE to the trend sleeve, not an addition. It should REPLACE `trend_tsmom` in
`combined_book.default_multistrat_specs` at the next FRESH cadence anchor (write-once seal — do not re-seal an
existing anchor). The genuinely-NEW futures family (CARRY / curve-roll) still needs the historical term structure
(Norgate individual contracts; yfinance front-month gives trend only).

Plugs into the pod harness: {@SYM: weight} -> paper_book_positions (book_type='futures_trend', model_version
'futures_tsmom:v1'). NEVER trades or moves money.

    python -m app.evals.futures_pod backtest     # deep TSMOM + corr_to_SPY + corr to ETF trend
    python -m app.evals.futures_pod snapshot        # persist + seal today's futures-trend book
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text

from . import cost_model as _cm

log = logging.getLogger(__name__)

FUTURES_MODEL_VERSION = "futures_tsmom:v1"
FUTURES_HORIZON_DAYS = 30
BENCHMARK = "SPY"
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("futures_trend")   # futures_liquid
MOM_LOOKBACK_M = 12       # trailing 12-1 month time-series momentum
VOL_WINDOW_M = 12         # trailing window for inverse-vol sizing
CONTRACTS = ["@CL", "@GC", "@SI", "@NG", "@HG", "@ZC", "@ZN", "@ZB", "@ZT", "@6E", "@6J", "@6B", "@ES", "@NQ"]


def _shift(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    i = y * 12 + (m - 1) + k
    return f"{i // 12}-{i % 12 + 1:02d}"


def _load(conn) -> tuple[dict, dict]:
    """({sym: {ym: close}}, {sym: {ym: return}}) for the futures set from market_price_daily. Never raises."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    closes, rets = {}, {}
    for s in CONTRACTS:
        try:
            rows = conn.execute(text("SELECT ts, close FROM market_price_daily WHERE symbol=:s AND region='us' "
                                     "AND close IS NOT NULL ORDER BY ts"), {"s": s}).fetchall()
        except Exception:
            conn.rollback(); rows = []
        cl = _monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in rows])
        closes[s] = cl; rets[s] = _monthly_returns_from_closes(cl)
    return closes, rets


def futures_weights(t: str, closes: dict, rets: dict) -> dict:
    """Per-market TSMOM at month `t`: sign(trailing 12-1m return) inverse-trailing-vol sized, gross-normalized to
    1 (net exposure allowed — directional). PIT (only data <= t). Never raises."""
    w = {}
    for s in CONTRACTS:
        cl = closes.get(s, {})
        p_now, p_old = cl.get(_shift(t, -1)), cl.get(_shift(t, -(MOM_LOOKBACK_M + 1)))
        if not (p_now and p_old and p_old > 0):
            continue
        sig = 1.0 if p_now > p_old else -1.0
        hist = [rets[s][m] for m in sorted(rets[s]) if m <= t][-VOL_WINDOW_M:]
        if len(hist) < 6:
            continue
        mu = sum(hist) / len(hist)
        vol = (sum((x - mu) ** 2 for x in hist) / len(hist)) ** 0.5
        if vol > 0:
            w[s] = sig / vol
    g = sum(abs(x) for x in w.values()) or 1.0
    return {s: x / g for s, x in w.items()}


def net_return_series() -> dict:
    """{ym: net monthly return} of the futures-trend sleeve — for cross-pod corr + the risk-allocation overlay."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            closes, rets = _load(conn)
        months = sorted(set().union(*[set(closes[s]) for s in CONTRACTS]))
        prev = {}
        for i in range(len(months) - 1):
            t, nxt = months[i], months[i + 1]
            w = futures_weights(t, closes, rets)
            if not w:
                continue
            r = sum(wt * (rets[s].get(nxt) or 0.0) for s, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = float(r - COST_BPS / 10000.0 * turn); prev = w
    except Exception as e:
        log.warning("futures net_return_series failed: %s", e)
        return {}
    return out


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward TSMOM on the futures set. Report Sharpe/maxDD, per-regime, corr_to_SPY, and corr
    to the existing ETF trend sleeve (the overlap check). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from . import trend_pod as tp, tailhedge_pod as th
    from collections import defaultdict
    with get_engine().connect() as conn:
        closes, rets = _load(conn)
        spy = th._sym_monthly_returns(conn, BENCHMARK)
    net = net_return_series()
    if len(net) < 24:
        return {"test": "futures_pod", "ok": False, "error": "insufficient_history", "n": len(net)}
    dates = sorted(net); series = [net[d] for d in dates]
    ppy = 12.0
    _, _, sh = _sharpe(series, ppy); mdd, calmar, _ = _dd_calmar_sortino(series)
    reg = defaultdict(list)
    for d in dates:
        reg[_regime(f"{d}-15")].append(net[d])
    per_regime = {k: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None)}
                  for k, v in reg.items()}

    def corr_to(other):
        ms = sorted(set(net) & set(other))
        return round(_pearson([net[m] for m in ms], [float(other[m]) for m in ms]), 3) if len(ms) >= 12 else None
    return {"test": "futures_pod", "ok": True, "n_months": len(net), "n_contracts": len(CONTRACTS),
            "span": f"{dates[0]}..{dates[-1]}",
            "sharpe_net10bps": round(sh or 0, 3), "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": corr_to(spy), "corr_to_etf_trend": corr_to(tp.net_return_series()),
            "per_regime_net": per_regime,
            "caveats": ["Real front-month continuous futures (yfinance, 2005+) — 16x the ETF trend pod's Sharpe on "
                        "the same family. UPGRADE the trend sleeve; do NOT add alongside (corr 0.62 to ETF trend).",
                        "TSMOM only (front-month continuous). Futures CARRY/curve-roll = the genuinely-new family, "
                        "needs the historical term structure (Norgate); yfinance front-month can't express it.",
                        "Per-market/directional (net-exposure), inverse-vol sized; net of 10bps x turnover."]}


def persist_futures_book(anchor: str | None = None, *, model_version: str = FUTURES_MODEL_VERSION,
                         book_type: str = "futures_trend", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the futures-trend book at `anchor`. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            closes, rets = _load(conn)
            t = ym if any(ym in closes[s] for s in CONTRACTS) else max(
                (m for s in CONTRACTS for m in closes[s] if m <= ym), default=None)
            if t is None:
                return {"ok": False, "error": "no_futures_data", "anchor": anchor}
            weights = futures_weights(t, closes, rets)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {s: "futures" for s in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_futures_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def _summary(o) -> str:
    if not o.get("ok"):
        return f"FUTURES POD: {o.get('error')}"
    return "\n".join([
        f"FUTURES TSMOM POD: months={o['n_months']} contracts={o['n_contracts']} span={o['span']}",
        f"  Sharpe net={o['sharpe_net10bps']} maxDD={o['max_drawdown']} | corr_to_SPY={o['corr_to_spy']} "
        f"corr_to_ETF_trend={o['corr_to_etf_trend']}",
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_futures_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
