# app/evals/portfolio_metrics.py
"""Institutional portfolio evaluation — turns per-name forecasts into portfolios
and scores them the way an investment desk is judged: alpha and reward-vs-risk.

Input is the harness's persisted `rank_rows` — one row per (symbol, anchor,
horizon) with an `implied_return` (the model's signal) and the realized forward
`realized_return`. We treat each anchor as a rebalance, build portfolios from the
signal, hold to the horizon, and string the per-anchor realized returns into a
performance time series → risk-adjusted metrics.

Portfolios built each rebalance:
  - long-short (dollar-neutral), optionally SECTOR-NEUTRAL — the pure alpha book;
  - long-only tilt vs an equal-weight benchmark ("the market") — the beat-the-index book.

Benchmarks: equal-weight universe ("market"); optionally a consensus/analyst
signal ("beat analysts"). Everything is computed on realized returns from
pit_context, so it is memorization-free when the signal came from a cutoff-matched
model. Use quarterly anchors with a <=90d horizon for NON-overlapping periods.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _std(xs, ddof: int = 1):
    xs = [x for x in xs if x is not None]
    if len(xs) <= ddof:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - ddof))


def _zscore_neutral(cross: list[dict], sector_neutral: bool) -> dict[str, float]:
    """Cross-sectional signal → dollar-neutral weights (optionally within sector)."""
    groups = defaultdict(list)
    for r in cross:
        key = r["sector"] if sector_neutral else "_ALL_"
        groups[key].append(r)
    raw: dict[str, float] = {}
    for grp in groups.values():
        vals = [r["implied_return"] for r in grp]
        m = sum(vals) / len(vals)
        for r in grp:
            raw[r["symbol"]] = r["implied_return"] - m   # demeaned = dollar-neutral tilt
    gross = sum(abs(w) for w in raw.values())
    if gross <= 0:
        return {s: 0.0 for s in raw}
    return {s: w / gross for s, w in raw.items()}        # scale to gross exposure 1


def _long_only_weights(cross: list[dict], sector_neutral: bool,
                       active_frac: float = 1.0) -> dict[str, float]:
    """Equal-weight benchmark + active tilt from the signal (long-only, sums to 1)."""
    n = len(cross)
    bench = 1.0 / n
    ls = _zscore_neutral(cross, sector_neutral)          # sums to 0
    w = {r["symbol"]: max(0.0, bench + active_frac * ls.get(r["symbol"], 0.0)) for r in cross}
    tot = sum(w.values())
    return {s: x / tot for s, x in w.items()} if tot > 0 else {r["symbol"]: bench for r in cross}


def _turnover(prev: dict[str, float], cur: dict[str, float]) -> float:
    keys = set(prev) | set(cur)
    return 0.5 * sum(abs(cur.get(k, 0.0) - prev.get(k, 0.0)) for k in keys)


def _perf(returns: list[float], ppy: float, benchmark: list[float] | None = None) -> dict:
    """Risk-adjusted stats for a period-return series (ppy = periods per year)."""
    n = len(returns)
    if n < 2:
        return {"n_periods": n}
    mean_p = sum(returns) / n
    sd_p = _std(returns) or 0.0
    ann_ret = mean_p * ppy
    ann_vol = sd_p * math.sqrt(ppy)
    sharpe = (ann_ret / ann_vol) if ann_vol > 0 else None
    downside = [min(0.0, r) for r in returns]
    dd_sd = math.sqrt(sum(d ** 2 for d in downside) / n)
    sortino = (ann_ret / (dd_sd * math.sqrt(ppy))) if dd_sd > 0 else None
    # max drawdown on the compounded equity curve
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in returns:
        eq *= (1.0 + r)
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1.0)
    calmar = (ann_ret / abs(mdd)) if mdd < 0 else None
    hit = sum(1 for r in returns if r > 0) / n
    out = {
        "n_periods": n, "ann_return": ann_ret, "ann_vol": ann_vol,
        "sharpe": sharpe, "sortino": sortino, "max_drawdown": mdd,
        "calmar": calmar, "hit_rate": hit, "mean_period_return": mean_p,
    }
    if benchmark is not None and len(benchmark) == n:
        excess = [r - b for r, b in zip(returns, benchmark)]
        te = _std(excess)
        out["ann_excess_return"] = _mean(excess) * ppy
        out["tracking_error"] = (te * math.sqrt(ppy)) if te else None
        out["information_ratio"] = (out["ann_excess_return"] / out["tracking_error"]
                                    if out.get("tracking_error") else None)
        # market-model regression: r = alpha + beta*b
        bmean = sum(benchmark) / n
        bvar = sum((b - bmean) ** 2 for b in benchmark) / n
        if bvar > 0:
            cov = sum((r - mean_p) * (b - bmean) for r, b in zip(returns, benchmark)) / n
            beta = cov / bvar
            alpha_p = mean_p - beta * bmean
            out["beta"] = beta
            out["alpha_ann"] = alpha_p * ppy
    return out


def evaluate(rank_rows: list[dict[str, Any]], *, horizon: int,
             sector_neutral: bool = True, top_frac: float = 0.20,
             cost_bps: float = 10.0) -> dict[str, Any]:
    """Full portfolio scorecard for one horizon (quarterly-rebalanced)."""
    rows = [r for r in rank_rows if int(r.get("horizon") or 0) == int(horizon)
            and r.get("implied_return") is not None and r.get("realized_return") is not None]
    by_anchor = defaultdict(list)
    for r in rows:
        by_anchor[str(r["anchor"])[:10]].append(r)
    anchors = sorted(by_anchor)
    ppy = 365.0 / float(horizon)
    ls_ret, lo_ret, bench_ret = [], [], []
    ls_turn, lo_turn = [], []
    prev_ls, prev_lo = {}, {}
    for a in anchors:
        cross = by_anchor[a]
        if len(cross) < 5:
            continue
        ls_w = _zscore_neutral(cross, sector_neutral)
        lo_w = _long_only_weights(cross, sector_neutral)
        realized = {r["symbol"]: r["realized_return"] for r in cross}
        ls_ret.append(sum(ls_w[s] * realized[s] for s in ls_w))
        lo_ret.append(sum(lo_w[s] * realized[s] for s in lo_w))
        bench_ret.append(sum(realized.values()) / len(realized))     # equal-weight market
        ls_turn.append(_turnover(prev_ls, ls_w))
        lo_turn.append(_turnover(prev_lo, lo_w))
        prev_ls, prev_lo = ls_w, lo_w
    if len(ls_ret) < 2:
        return {"ok": False, "reason": "too_few_rebalances", "n": len(ls_ret)}

    cost = cost_bps / 10000.0
    ls_net = [r - cost * t for r, t in zip(ls_ret, ls_turn)]
    lo_net = [r - cost * t for r, t in zip(lo_ret, lo_turn)]
    return {
        "ok": True, "horizon": int(horizon), "sector_neutral": sector_neutral,
        "n_rebalances": len(ls_ret), "periods_per_year": round(ppy, 2),
        "avg_turnover": {"long_short": _mean(ls_turn), "long_only": _mean(lo_turn)},
        "market_benchmark": _perf(bench_ret, ppy),
        "long_short_gross": _perf(ls_ret, ppy),                       # pure alpha book
        "long_short_net": _perf(ls_net, ppy),                         # after cost_bps
        "long_only_vs_market_gross": _perf(lo_ret, ppy, benchmark=bench_ret),
        "long_only_vs_market_net": _perf(lo_net, ppy, benchmark=bench_ret),
    }
