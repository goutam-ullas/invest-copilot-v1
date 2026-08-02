# app/evals/carry_pod.py
"""CARRY / CURVE pod — bond-duration carry timing from the Treasury curve. A DIFFERENT return driver (the term/
carry premium), not equity selection and not price momentum.

The cheapest genuinely-new pod: it needs ZERO new data (the FRED curve + the TLT ETF are already loaded). The
signal is macro carry, so it is structurally distinct from the equity ensemble (stock selection), the rotation
pod (sector ETFs), and the trend pod (time-series momentum). Whether it actually DIVERSIFIES the book is decided
empirically (corr_to_SPY + corr to the existing pods + pod_admission) — a carry-timed duration position overlaps
the trend pod's bond leg, so this is a FALSIFICATION-first prototype: if it's redundant, that's a fast honest no.

SIGNAL (per anchor month, PIT): curve slope = DGS10 − DGS2 (FRED, latest value <= anchor). A steep curve = high
roll-down carry for long duration -> LONG TLT; an inverted curve -> SHORT duration. Position =
clip(slope / SLOPE_SCALE, -1, 1). Deterministic + PIT (FRED + prices <= anchor) -> a clean backtest, 2014+ (the
depth of the daily-treasury FRED series).

DATA CAVEAT: DGS10/DGS2 are only 2014+ in macro_fred_series, so the backtest is ~2014-2026 (shallower than the
other ETF pods). Cross-asset carry (adding credit-carry via BAA10Y (deep) + USD-carry) is the documented
follow-up if this axis shows edge + orthogonality.

Plugs into the pod harness: {ETF: weight} -> paper_book_positions (book_type='carry_curve', own model_version
'carry_curve:v1', 90d horizon) -> write-once sealed -> combined_book. NEVER trades or moves money.

    python -m app.evals.carry_pod backtest     # deep 2014+ walk-forward + per-regime + corr_to_SPY
    python -m app.evals.carry_pod snapshot       # persist + seal today's carry book (free)
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

from sqlalchemy import text

from .rotation_pod import _prev_ym, _next_ym

from . import cost_model as _cm

# TOTAL RETURN: reads close_tr, not close. `close` is split-adjusted ONLY, so this pod was
# dividend-blind in BOTH signal and realized return (TLT −3.44%/yr, HYG −6.31%/yr). NULL must
# stay NULL — an instrument without coverage is ABSENT from the book, never silently priced
# off `close`. See app/evals/price_source.py.
log = logging.getLogger(__name__)

CARRY_MODEL_VERSION = "carry_curve:v1"
CARRY_HORIZON_DAYS = 90
DURATION_ETF = "TLT"        # the long-duration vehicle the carry signal times
BENCHMARK = "SPY"
SLOPE_SCALE = 1.5           # a +1.5pp curve slope -> full long; scales the position in [-1, 1]
# F9: per-instrument rate from cost_model, not a flat 10bps. One constant spanned G10 FX
# (~1.5bps) to mid-cap equity (~15bps) — a ~10x real range collapsed to a single number.
COST_BPS = _cm.cost_bps_for("carry_curve")   # etf_broad


def _fred_monthly(conn, series_id: str) -> dict:
    """{ 'YYYY-MM': latest value on/before month-end } for a FRED series from macro_fred_series (PIT)."""
    rows = conn.execute(text("SELECT CAST(date AS text) d, value FROM macro_fred_series "
                             "WHERE series_id=:s AND value IS NOT NULL ORDER BY date"), {"s": series_id}).fetchall()
    out: dict = {}
    for d, v in rows:
        ym = str(d)[:7]
        out[ym] = float(v)          # ORDER BY date -> last write per month wins = the month's latest print
    # forward-fill gaps so every month has the most-recent known value (PIT: uses only past prints)
    return out


def _slope_series(conn) -> dict:
    """{ym: curve slope DGS10-DGS2} forward-filled, PIT."""
    ten = _fred_monthly(conn, "DGS10"); two = _fred_monthly(conn, "DGS2")
    months = sorted(set(ten) | set(two))
    out, last10, last2 = {}, None, None
    for ym in months:
        last10 = ten.get(ym, last10); last2 = two.get(ym, last2)
        if last10 is not None and last2 is not None:
            out[ym] = last10 - last2
    return out


def carry_weight(slope: float, *, scale: float = SLOPE_SCALE) -> float:
    """Duration position in [-1, 1] from the curve slope: steep (+carry) -> long TLT, inverted -> short."""
    w = slope / scale
    return max(-1.0, min(1.0, w))


def _tlt_monthly_returns(conn) -> dict:
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                             "AND close_tr IS NOT NULL ORDER BY ts"), {"s": DURATION_ETF}).fetchall()
    return _monthly_returns_from_closes(_monthly_closes_from_history([{"ts": str(r[0]), "close": r[1]} for r in rows]))


def backtest(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward: carry-time the duration position at month t (slope <= t), hold TLT for t+1.
    Report Sharpe/maxDD, per-regime, net-of-cost, corr_to_SPY. Deterministic + PIT. Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from app.engines.macro_regime_outcomes import _monthly_closes_from_history, _monthly_returns_from_closes
    with get_engine().connect() as conn:
        slope = _slope_series(conn)
        tlt = _tlt_monthly_returns(conn)
        spy_rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol='SPY' "
                                     "AND region='us' AND close_tr IS NOT NULL ORDER BY ts")).fetchall()
        spy = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))
    months = sorted(m for m in slope if m in tlt or _next_ym(m) in tlt)
    if len(months) < 24:
        return {"test": "carry_pod", "ok": False, "error": "insufficient_history", "n_months": len(months)}
    gross, net, turns, prev, dates = [], [], [], 0.0, []
    reg_ret = defaultdict(list); net_exp = []
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        if nxt not in tlt:
            continue
        w = carry_weight(slope[t])
        r = w * tlt[nxt]
        turn = abs(w - prev)
        gross.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        net_exp.append(w); dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None),
                        "mean_monthly": round(sum(v) / len(v), 4) if v else None} for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "carry_pod", "ok": True, "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "avg_net_exposure": round(sum(net_exp) / len(net_exp), 3) if net_exp else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["DEEP + PIT (FRED curve + TLT), 2014+ (daily-treasury FRED depth) — shallower than the "
                        "other ETF pods.",
                        "Single-asset duration-carry timer -> OVERLAPS the trend pod's bond leg; the corr gate "
                        "(corr_to_SPY + corr to trend/rotation) decides if it is a distinct diversifier.",
                        "Cross-asset carry (credit via BAA10Y (deep) + USD) is the follow-up if this axis has edge.",
                        "Monthly rebalance, 1-month hold; net of 10bps x turnover."]}


def carry_return_series(anchors, *, horizon_months: int = 12) -> dict:
    """{anchor: realized return} — carry-time the duration position at each anchor's MONTH, hold `horizon_months`
    of TLT returns. For placing the carry pod on the equity book's grid (cross-pod corr). Never raises."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out = {}
    try:
        with get_engine().connect() as conn:
            slope = _slope_series(conn); tlt = _tlt_monthly_returns(conn)
    except Exception as e:
        log.warning("carry_return_series failed: %s", e)
        return {}
    for anchor in anchors:
        ym = str(anchor)[:7]
        if ym not in slope:
            continue
        w = carry_weight(slope[ym])
        acc, k = 1.0, 0
        for i in range(1, horizon_months + 1):
            mr = tlt.get(_next_ym(ym, i))
            if mr is not None:
                acc *= (1.0 + mr); k += 1
        out[anchor] = w * ((acc - 1.0) if k > 0 else 0.0)
    return out


def net_return_series() -> dict:
    """{ym: net monthly return} of the carry backtest — for PIT trailing-vol in the risk-allocation layer."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            slope = _slope_series(conn); tlt = _tlt_monthly_returns(conn)
        months = sorted(m for m in slope if _next_ym(m) in tlt)
        prev = 0.0
        for t in months:
            nxt = _next_ym(t)
            w = carry_weight(slope[t]); r = w * tlt[nxt]
            out[nxt] = r - COST_BPS / 10000.0 * abs(w - prev); prev = w
    except Exception as e:
        log.warning("carry net_return_series failed: %s", e)
        return {}
    return out


def persist_carry_book(anchor: str | None = None, *, model_version: str = CARRY_MODEL_VERSION,
                       book_type: str = "carry_curve", region: str = "us") -> dict:
    """FREE. Build + persist + SEAL the carry (duration) book at `anchor`. DETERMINISTIC -> own model_version.
    Write-once sealed via the shared _persist_book. Never raises."""
    from . import forward_ledger as fl
    from datetime import date as _date
    anchor = anchor or _date.today().isoformat()
    ym = anchor[:7]
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            slope = _slope_series(conn)
            s = slope.get(ym) or slope.get(max((m for m in slope if m <= ym), default=None))
            if s is None:
                return {"ok": False, "error": "no_curve_data", "anchor": anchor}
            w = carry_weight(s)
            if abs(w) < 1e-9:
                return {"ok": False, "error": "flat_signal", "anchor": anchor}
            weights = {DURATION_ETF: w}
            diag, commit = fl._persist_book(conn, anchor, model_version, book_type, weights,
                                            {DURATION_ETF: "rates_long"}, region)
    except Exception as e:
        log.warning("persist_carry_book failed: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "anchor": anchor, "model_version": model_version, "book_type": book_type,
            "n_positions": len(weights), "slope": round(s, 3), "weight": round(w, 3), "diagnostics": diag,
            "commitment_digest": (commit or {}).get("committed_digest"),
            "first_seal": (commit or {}).get("first_seal")}


# ---------------------------------------------------------------------------
# v2 — CROSS-ASSET carry (duration + credit + USD), cross-sectional L/S. More market-neutral than the single-asset
# duration timer -> aims to LOWER the trend-pod overlap (v1 was 0.38 to trend from shared TLT exposure).
#
# RESULT (2026-07-26, 2014-2026): v2 is DRAMATICALLY more orthogonal (corr to trend 0.019 vs v1's 0.38, corr_to_SPY
# -0.004, net exposure ~0) BUT much weaker (Sharpe 0.128 vs v1's 0.293) -> pod_admission REJECTS (below the 0.20
# alpha bar, "dilutes, no lift"). FINDING: v1's edge is the DIRECTIONAL duration timing (curve predicting bond
# price), not cross-sectional carry — demeaning it away trades too much alpha for orthogonality. KEEP v1 as the
# admitted carry pod; v2 is the documented negative (not admitted/sealed/in specs).
# ---------------------------------------------------------------------------

XASSET_MODEL_VERSION = "carry_xasset:v2"
XASSET_HORIZON_DAYS = 90
# asset -> (carry-proxy label). Direction: HIGH proxy -> the asset's price tends to rally -> LONG.
#   TLT: curve slope (steep -> duration roll-down). HYG: credit spread (wide -> credit cheap, contrarian carry).
#   UUP: fed funds level (high US rate -> USD carry).
XASSET = {"TLT": "slope", "HYG": "baa", "UUP": "ff"}
XASSET_TRAIL_M = 60      # trailing window for the carry z-score (PIT, expanding-capped)


def _carry_proxies(conn) -> dict:
    """{asset: {ym: carry proxy}} — the per-asset carry signal (curve slope / credit spread / fed funds). Gaps in
    the monthly FRED series are handled by the `<= ym` fallback in xasset_weights (PIT latest-known value)."""
    return {"TLT": _slope_series(conn),
            "HYG": _fred_monthly(conn, "BAA10Y"),
            "UUP": _fred_monthly(conn, "FEDFUNDS")}


def _zc(vals):
    v = [x for x in vals if x is not None]
    if len(v) < 6:
        return None
    mu = sum(v) / len(v); sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5
    return (mu, sd or 1.0)


def xasset_weights(ym: str, proxies: dict, *, trail: int = XASSET_TRAIL_M) -> dict:
    """Cross-sectional carry L/S at month `ym`: each asset's carry z-scored vs its OWN trailing history (PIT),
    then cross-sectionally DEMEANED (long relatively-high-carry / short relatively-low-carry) and gross-normalized
    to 1. Net ~0. Assets without enough history are dropped."""
    zc = {}
    for asset, series in proxies.items():
        hist = [series[m] for m in sorted(series) if m < ym][-trail:]
        cur = series.get(ym) or (series.get(max((m for m in series if m <= ym), default=None)))
        st = _zc(hist)
        if cur is None or st is None:
            continue
        mu, sd = st
        zc[asset] = (cur - mu) / sd
    if len(zc) < 2:
        return {}
    mean_z = sum(zc.values()) / len(zc)
    raw = {a: (z - mean_z) for a, z in zc.items()}          # cross-sectional demean -> L/S
    gross = sum(abs(w) for w in raw.values())
    if gross <= 0:
        return {}
    return {a: w / gross for a, w in raw.items()}


def backtest_xasset(*, use_db: bool = True) -> dict:
    """Deep monthly walk-forward for the cross-asset carry L/S. Same reporting as backtest(). Never raises."""
    if use_db:
        from . import book_backtest as bb
        bb._ensure_env()
    from ..db import get_engine
    from .factor_confirm import _sharpe, _dd_calmar_sortino
    from .deep_backbone import _regime
    from .combined_book import _pearson
    from app.engines.macro_regime_outcomes import (_monthly_closes_from_history, _monthly_returns_from_closes)
    with get_engine().connect() as conn:
        proxies = _carry_proxies(conn)
        rets = {}
        for a in XASSET:
            rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                                     "AND close_tr IS NOT NULL ORDER BY ts"), {"s": a}).fetchall()
            rets[a] = _monthly_returns_from_closes(_monthly_closes_from_history(
                [{"ts": str(r[0]), "close": r[1]} for r in rows]))
        spy_rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol='SPY' "
                                     "AND region='us' AND close_tr IS NOT NULL ORDER BY ts")).fetchall()
        spy = _monthly_returns_from_closes(_monthly_closes_from_history(
            [{"ts": str(r[0]), "close": r[1]} for r in spy_rows]))
    months = sorted(m for m in proxies["TLT"] if all(_next_ym(m) in rets[a] for a in XASSET))
    if len(months) < 24:
        return {"test": "carry_xasset", "ok": False, "error": "insufficient_history", "n_months": len(months)}
    net, gross_r, turns, prev, dates, net_exp = [], [], [], {}, [], []
    reg_ret = defaultdict(list)
    for i in range(len(months) - 1):
        t = months[i]; nxt = _next_ym(t)
        w = xasset_weights(t, proxies)
        if not w:
            continue
        r = sum(wt * (rets[a].get(nxt) or 0.0) for a, wt in w.items())
        turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
        gross_r.append(r); net.append(r - COST_BPS / 10000.0 * turn); turns.append(turn); prev = w
        net_exp.append(sum(w.values())); dates.append(nxt)
        reg_ret[_regime(f"{nxt}-15")].append(r - COST_BPS / 10000.0 * turn)
    ppy = 12.0
    _, _, sh_g = _sharpe(gross_r, ppy); _, _, sh_n = _sharpe(net, ppy)
    mdd, calmar, _ = _dd_calmar_sortino(net)
    per_regime = {reg: {"n": len(v), "sharpe": (round(_sharpe(v, ppy)[2], 3) if len(v) >= 6 else None)}
                  for reg, v in reg_ret.items()}
    aligned = [(net[i], spy.get(dates[i])) for i in range(len(net)) if spy.get(dates[i]) is not None]
    corr_spy = _pearson([a for a, _ in aligned], [b for _, b in aligned]) if len(aligned) >= 12 else None
    return {"test": "carry_xasset", "ok": True, "n_months": len(net),
            "span": f"{dates[0]}..{dates[-1]}" if dates else None,
            "avg_turnover": round(sum(turns) / len(turns), 3) if turns else None,
            "avg_net_exposure": round(sum(net_exp) / len(net_exp), 3) if net_exp else None,
            "sharpe_gross": round(sh_g or 0, 3), "sharpe_net10bps": round(sh_n or 0, 3),
            "max_drawdown": round(mdd or 0, 3), "calmar": round(calmar or 0, 3),
            "corr_to_spy": (round(corr_spy, 3) if corr_spy is not None else None),
            "per_regime_net": per_regime,
            "caveats": ["Cross-asset carry L/S {TLT curve, HYG credit-spread, UUP fed-funds} — cross-sectionally "
                        "demeaned (market-neutral-ish) to REDUCE the single-asset trend overlap.",
                        "2014+ (curve/fed-funds FRED depth). Split-adj prices -> the signal predicts PRICE returns "
                        "(not coupon income), same as v1.",
                        "Monthly rebalance; net of 10bps x turnover."]}


def xasset_net_return_series() -> dict:
    """{ym: net monthly return} of the cross-asset carry backtest — for cross-pod corr + risk-parity vols."""
    from . import book_backtest as bb
    bb._ensure_env()
    from ..db import get_engine
    from app.engines.macro_regime_outcomes import (_monthly_closes_from_history, _monthly_returns_from_closes)
    out: dict = {}
    try:
        with get_engine().connect() as conn:
            proxies = _carry_proxies(conn)
            rets = {}
            for a in XASSET:
                rows = conn.execute(text("SELECT ts, close_tr FROM market_price_daily WHERE symbol=:s AND region='us' "
                                         "AND close_tr IS NOT NULL ORDER BY ts"), {"s": a}).fetchall()
                rets[a] = _monthly_returns_from_closes(_monthly_closes_from_history(
                    [{"ts": str(r[0]), "close": r[1]} for r in rows]))
        months = sorted(m for m in proxies["TLT"] if all(_next_ym(m) in rets[a] for a in XASSET))
        prev = {}
        for t in months:
            nxt = _next_ym(t)
            w = xasset_weights(t, proxies)
            if not w:
                continue
            r = sum(wt * (rets[a].get(nxt) or 0.0) for a, wt in w.items())
            turn = 0.5 * sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in set(w) | set(prev))
            out[nxt] = r - COST_BPS / 10000.0 * turn; prev = w
    except Exception as e:
        log.warning("xasset_net_return_series failed: %s", e)
        return {}
    return out


def _summary(o) -> str:
    if not o.get("ok"):
        return f"CARRY POD: {o.get('error')} (n_months={o.get('n_months')})"
    return "\n".join([
        f"CARRY POD (curve-carry duration): months={o['n_months']} span={o['span']} "
        f"avg_net_exp={o.get('avg_net_exposure')}",
        f"  Sharpe gross={o['sharpe_gross']} net10bps={o['sharpe_net10bps']} maxDD={o['max_drawdown']} "
        f"calmar={o['calmar']} turnover={o['avg_turnover']} | corr_to_SPY={o.get('corr_to_spy')}",
        "  per-regime (net): " + ", ".join(f"{k}={v['sharpe']}(n{v['n']})" for k, v in o["per_regime_net"].items()),
    ] + ["  " + c for c in o["caveats"]])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import sys
    mode = sys.argv[1] if len(sys.argv) > 1 else "backtest"
    if mode == "snapshot":
        from . import book_backtest as bb
        bb._ensure_env()
        print(json.dumps(persist_carry_book(), indent=2, default=str))
    else:
        res = backtest(use_db="--no-db" not in sys.argv)
        print(json.dumps(res, indent=2, default=str))
        print("\n" + _summary(res))
