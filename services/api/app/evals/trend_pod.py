# app/evals/trend_pod.py
"""CROSS-ASSET TREND / MANAGED-FUTURES pod — a time-series-momentum book over broad asset-class ETFs
(rates, credit, metals, commodities, USD, REITs, intl equity).

The classic CRISIS-ALPHA diversifier and the most orthogonal pod in the program: it trades a genuinely DIFFERENT
asset class than the equity book AND the sector-rotation pod (which are both long-biased EQUITY). Time-series
momentum goes LONG whatever is trending up and SHORT whatever is trending down, so in an equity drawdown it
naturally rotates long safe-havens (Treasurys/gold) and short risk — the payoff that makes managed-futures
negatively correlated to equities when it matters. Honest prior: TSMOM is a REAL but MODEST premium (~0.3-0.5
standalone Sharpe historically); this pod's value is DIVERSIFICATION, judged by pod_admission on
correlation/crisis-hedge, not standalone alpha.

DETERMINISTIC + PIT + survivorship-free (ETFs don't delist): no LLM firewall. Backtest runs on deep monthly
asset-class ETF returns (realistic common panel ~2007-2011+ after the yfinance backfill — younger than the
sector SPDRs, so it misses dot-com; still spans GFC / 2015 / COVID / 2022-inflation). CLOSE-ONLY (no daily
highs/lows deep in history) → trailing-return / vol signals only, no Donchian/breakout.

Three DELIBERATE differences from rotation_pod:
  1. TIME-SERIES (absolute) momentum per asset, NOT cross-sectional ranking — each asset's own trend sets its
     sign, so the book can be net-directional (long bonds / short equity in a crisis) = the crisis hedge.
  2. NO credit-crisis FLAT guard — trend-following IS the crisis strategy (it earns in GFC/COVID by being short
     risk); flattening it would remove its whole reason to exist. (rotation needs the guard; trend does not.)
  3. SPY is EXCLUDED from the tradeable universe (benchmark/corr leg only), so corr_to_SPY stays honest and the
     book is a genuine non-US-equity overlay.

SIGNAL (per anchor month, PIT): per asset, trend = mean of trailing {3,6,12}m compound returns; position =
sign(trend) / trailing-vol (inverse-vol risk scaling, robust binary sign — no magnitude fitting), then
GROSS-normalized to 1 (net floats). Plugs into the pod harness: {ETF: weight} -> paper_book_positions
(book_type='trend_tsmom', own deterministic model_version 'trend_tsmom:v1') -> write-once sealed -> settle at
~90d -> combined_book. NEVER trades or moves money.

    python -m app.evals.trend_pod backtest     # deep walk-forward + per-regime + net-of-cost + corr_to_SPY
    python -m app.evals.trend_pod snapshot       # persist + seal today's trend book (free)
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _prev_ym, _next_ym   # reuse the month arithmetic

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

TREND_MODEL_VERSION = "trend_tsmom:v1"          # DETERMINISTIC pod -> its own arm, not the LLM arms
TREND_HORIZON_DAYS = 90
LOOKBACKS_M = (3, 6, 12)                          # blended time-series-momentum lookbacks
VOL_LOOKBACK_M = 12                              # trailing window for inverse-vol scaling
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("trend_tsmom")   # etf_broad

# Tradeable cross-asset sleeve (SPY EXCLUDED — benchmark/corr only). Asset-class label per ETF for diagnostics.
TREND_ETFS: dict[str, str] = {
    "TLT": "rates_long", "IEF": "rates_int", "AGG": "bonds_agg",
    "HYG": "credit_hy", "LQD": "credit_ig",
    "GLD": "gold", "SLV": "silver",
    "DBC": "commodity_broad", "USO": "oil", "DBA": "agriculture",
    "UUP": "usd", "VNQ": "reit",
    "EEM": "equity_em", "EFA": "equity_dev_intl",
}
BENCHMARK = "SPY"


def _std(xs) -> float:
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5


def _monthly_returns(conn, symbol: str) -> dict:
    """{ 'YYYY-MM': monthly_return } for one symbol from market_price_daily (split-adjusted closes)."""
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close_tr IS NOT NULL ORDER BY ts"), {"s": symbol}).fetchall()
    hist = [{"ts": str(r[0]), "close": r[1]} for r in rows]
    return _monthly_returns_from_closes(_monthly_closes_from_history(hist))


def _load_trend_monthly_returns(conn) -> dict:
    """{etf: {ym: ret}} for the tradeable cross-asset ETFs (SPY excluded)."""
    return {etf: _monthly_returns(conn, etf) for etf in TREND_ETFS}


MIN_TRADEABLE_ETFS = 8      # need a real cross-asset spread before the book means anything
MIN_ROWS_PER_ETF = 250      # ~1y of daily closes


def coverage(conn) -> dict:
    """Data-readiness gate (the plan's step-0 assertion): per-ETF daily-row count + earliest date, and whether
    the tradeable universe is deep enough for the backtest. Never raises."""
    rows = {}
    for etf in TREND_ETFS:
        r = conn.execute(text("SELECT COUNT(*), MIN(ts), MAX(ts) FROM market_price_daily "
                              "WHERE symbol=:s AND region='us' AND close_tr IS NOT NULL"), {"s": etf}).fetchone()
        rows[etf] = {"rows": (r[0] if r else 0),
                     "earliest": (str(r[1])[:10] if r and r[1] else None),
                     "latest": (str(r[2])[:10] if r and r[2] else None)}
    ok = [e for e, v in rows.items() if v["rows"] >= MIN_ROWS_PER_ETF]
    return {"ok": len(ok) >= MIN_TRADEABLE_ETFS, "n_tradeable": len(ok),
            "min_required": MIN_TRADEABLE_ETFS, "per_etf": rows,
            "benchmark_spy_rows": (conn.execute(text(
                "SELECT COUNT(*) FROM market_price_daily WHERE symbol='SPY' AND region='us'")).scalar() or 0)}


def _trailing_vol(series: dict, ym: str, n: int = VOL_LOOKBACK_M) -> float | None:
    vals = [series.get(_prev_ym(ym, i)) for i in range(1, n + 1)]
    vals = [v for v in vals if v is not None]
    if len(vals) < max(3, n // 2):
        return None
    sd = _std(vals)
    return sd if sd > 0 else None


def _trend_signal(series: dict, ym: str, lookbacks=LOOKBACKS_M) -> float | None:
    """Blended time-series momentum: mean over lookbacks L of the compound trailing-L return (months ym-L..ym-1).
    Returns None if no lookback has enough data. PIT (uses only months strictly before ym)."""
    comps = []
    for L in lookbacks:
        acc, k = 1.0, 0
        for i in range(1, L + 1):
            r = series.get(_prev_ym(ym, i))
            if r is not None:
                acc *= (1.0 + r); k += 1
        if k >= max(2, L // 2):
            comps.append(acc - 1.0)
    if not comps:
        return None
    return sum(comps) / len(comps)


def _sign(x: float) -> float:
    return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)


def trend_weights(ym: str, mret: dict, *, lookbacks=LOOKBACKS_M, vol_lb: int = VOL_LOOKBACK_M) -> dict:
    """PIT {etf: weight} at month `ym`. Per asset: sign(blended trend) / trailing-vol (inverse-vol risk scaling),
    then GROSS-normalized to 1.0 (net floats — the directionality IS the crisis hedge). Assets without enough
    trailing history are dropped. All inputs use months strictly < ym."""
    raw = {}
    for e, series in mret.items():
        if _prev_ym(ym, 1) not in series:                 # must have a recent observation (still trading)
            continue
        tr = _trend_signal(series, ym, lookbacks)
        vol = _trailing_vol(series, ym, vol_lb)
        if tr is None or vol is None:
            continue
        s = _sign(tr)
        if s == 0.0:
            continue
        raw[e] = s / vol
    gross = sum(abs(w) for w in raw.values())
    if gross <= 0 or len(raw) < 2:
        return {}
    return {e: w / gross for e, w in raw.items()}          # gross == 1.0, net floats


# ---------------------------------------------------------------------------
# Deep backtest (monthly walk-forward) + per-regime + net-of-cost + corr_to_SPY
# ---------------------------------------------------------------------------

def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: build the TSMOM book at month t (data <= t), hold for t+1, string the returns.
    Report Sharpe/maxDD, per-NAMED-regime (GFC/COVID/inflation = the crisis-hedge test), net-of-cost, and the
    corr-to-SPY decorrelation number (the pod-admission input). Deterministic + PIT + survivorship-free. Never
    raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    with get_engine().connect() as conn:
        cov = coverage(conn)
        if not cov["ok"]:
            return {"test": "trend_pod", "ok": False, "error": "insufficient_coverage",
                    "n_tradeable": cov["n_tradeable"], "min_required": cov["min_required"],
                    "hint": "run scripts/backfill_asset_class_etfs.py"}
        mret = _load_trend_monthly_returns(conn)
        spy_ret = _monthly_returns(conn, BENCHMARK)
    all_months = sorted({m for e in mret for m in mret[e]})
    if len(all_months) < VOL_LOOKBACK_M + 4:
        return {"test": "trend_pod", "ok": False, "error": "insufficient_history", "n_months": len(all_months)}
    gross, net, turns, prev = [], [], [], {}
    reg_ret = defaultdict(list)
    net_exposure = []
    dates = []
    for i in range(VOL_LOOKBACK_M + 1, len(all_months) - 1):
        t = all_months[i]; nxt = all_months[i + 1]
        w = trend_weights(t, mret)
        r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        net_exposure.append(sum(w.values()) if w else 0.0)
        dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None} for reg, v in reg_ret.items()}
    aligned = [(net[i], spy_ret.get(dates[i])) for i in range(len(net)) if spy_ret.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "trend_pod", "ok": True, "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "avg_net_exposure": round(sum(net_exposure) / len(net_exposure), 3) if net_exposure else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["DEEP + PIT + survivorship-free (ETFs), CLOSE-ONLY. TSMOM is a modest premium — value is "
                        "DIVERSIFICATION (crisis hedge), not standalone alpha.",
                        "Common panel ~2007-2011+ (younger than the sector SPDRs; misses dot-com).",
                        "NO crisis-flat guard (trend IS the crisis strategy); net exposure FLOATS by design — "
                        "corr_to_SPY + pod_admission judge whether it is truly decorrelated.",
                        "Monthly rebalance, 1-month hold; net of 10bps x turnover."]}


def persist_trend_book(anchor: str | None = None, *, model_version: str = TREND_MODEL_VERSION,
                       book_type: str = "trend_tsmom", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the cross-asset TSMOM book at `anchor` (uses the anchor's month). DETERMINISTIC
    -> own model_version 'trend_tsmom:v1'. Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            mret = _load_trend_monthly_returns(conn)
            weights = trend_weights(ym, mret)
            if not weights:
                return {"ok": False, "error": "degenerate_book", "anchor": anchor}
            sectors = {etf: TREND_ETFS.get(etf) for etf in weights}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights, sectors, region)
    except Exception as e:
        log.warning("persist_trend_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


def trend_return_series(anchors, *, horizon_months: int = 12) -> dict:
    """{anchor: realized return} — build the TSMOM book at each anchor's MONTH, hold `horizon_months`, realize the
    book return over the hold. Used to place the trend hedge on the equity book's grid for the cross-pod
    diversification analysis. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out = {}
    try:
        with get_engine().connect() as conn:
            mret = _load_trend_monthly_returns(conn)
    except Exception as e:
        log.warning("trend_return_series failed: %s", e)
        return {}
    for anchor in anchors:
        ym = str(anchor)[:7]
        w = trend_weights(ym, mret)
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
    """{ 'YYYY-MM': net monthly return } of the deterministic TSMOM backtest (same walk-forward as backtest()),
    for PIT trailing-vol estimation in the combined risk-allocation layer. Deterministic + PIT. Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            mret = _load_trend_monthly_returns(conn)
        all_months = sorted({m for e in mret for m in mret[e]})
        prev: dict = {}
        for i in range(VOL_LOOKBACK_M + 1, len(all_months) - 1):
            t = all_months[i]; nxt = all_months[i + 1]
            w = trend_weights(t, mret)
            r = sum(wt * (mret[e].get(nxt) or 0.0) for e, wt in w.items()) if w else 0.0
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn
            prev = w
    except Exception as e:
        log.warning("trend net_return_series failed: %s", e)
        return {}
    return out


def _summary(o) -> str:
    if not o.get("ok"):
        return f"TREND POD: {o.get('error')} (n_months={o.get('n_months')})"
    L = [f"TREND POD (cross-asset TSMOM L/S): months={o['n_months']} span={o['span']} "
         f"avg_net_exp={o.get('avg_net_exposure')}",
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
        print(json.dumps(persist_trend_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
