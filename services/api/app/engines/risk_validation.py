"""Out-of-sample validation harness for the Monte Carlo engine.

Phase 7.55-C3: provides the calibration gate used to decide whether to
flip on the Phase C model upgrades (GARCH+jumps, t-copula). For every
rolling N-day window in a configurable history span, the harness fits
the MC distribution on the in-sample portion and measures how well the
predicted percentile bands match what actually happened in the
out-of-sample window. The key metric is the **5th-percentile hit rate**:
realized return should fall below the predicted P5 in roughly 5% of
windows. Hit rates significantly higher than 5% mean tails are
underestimated; significantly lower means the model is over-conservative.

Usage in code:
    from app.engines.risk_validation import backtest_mc_calibration
    result = backtest_mc_calibration(
        symbols=["SPY", "XLK", "XLF", "XLY", "XLE", "XLU"],
        weights=[0.50, 0.10, 0.10, 0.10, 0.10, 0.10],
        in_sample_days=252,
        out_sample_days=60,
        from_date="2010-01-01",
        to_date="2024-12-31",
        sampler="student_t",  # or "garch", "garch_jump", "tcopula"
    )

Usage from CLI:
    python -m services.api.scripts.risk_backtest

Output dict shape:
    {
      "ok": bool,
      "sampler": str,
      "in_sample_days": int,
      "out_sample_days": int,
      "windows": int,
      "hit_rate_p5": float,        # frac. of windows realized < P5  (target: 0.05)
      "hit_rate_p95": float,       # frac. of windows realized > P95 (target: 0.05)
      "hit_rate_inside_50": float, # frac. of windows P25 <= realized <= P75 (target: 0.50)
      "max_dd_coverage": float,    # frac. windows where predicted P5 max-DD >= realized DD
      "mean_realized_return": float,
      "mean_predicted_p50": float,
      "ks_statistic": float,       # KS distance between empirical and predicted distributions
    }
"""

from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _load_close_history(
    conn, symbol: str, from_date: str, to_date: str
) -> list[tuple[str, float]]:
    """Load full daily-close history for one symbol within a date range."""
    rows = conn.execute(text("""
        SELECT ts, close FROM market_price_daily
        WHERE symbol = :sym AND ts >= :start AND ts <= :end
        ORDER BY ts ASC
    """), {"sym": symbol, "start": from_date, "end": to_date}).fetchall()
    return [(str(ts), float(c)) for ts, c in rows]


def _aligned_returns_grid(
    series_by_symbol: dict[str, list[tuple[str, float]]],
) -> tuple[list[str], dict[str, list[float]]]:
    """Inner-join all symbol close series on date and return parallel
    arrays of daily returns. Caller can index by [position]."""
    if not series_by_symbol:
        return [], {}
    common: set[str] | None = None
    for ts_close in series_by_symbol.values():
        dates = {ts for ts, _ in ts_close}
        common = dates if common is None else common & dates
    common_sorted = sorted(common or [])
    if len(common_sorted) < 30:
        return common_sorted, {}

    closes_by_symbol = {
        sym: dict(ts_close) for sym, ts_close in series_by_symbol.items()
    }
    rets: dict[str, list[float]] = {sym: [] for sym in series_by_symbol}
    for i in range(1, len(common_sorted)):
        prev_ts = common_sorted[i - 1]
        curr_ts = common_sorted[i]
        for sym in series_by_symbol:
            p = closes_by_symbol[sym].get(prev_ts)
            c = closes_by_symbol[sym].get(curr_ts)
            if p and p > 0 and c is not None:
                rets[sym].append((c - p) / p)
            else:
                rets[sym].append(0.0)
    return common_sorted[1:], rets


def _ks_statistic(empirical: list[float], predicted: list[float]) -> float:
    """Kolmogorov-Smirnov distance between two empirical CDFs."""
    if not empirical or not predicted:
        return 0.0
    e = sorted(empirical)
    p = sorted(predicted)
    all_x = sorted(set(e + p))

    def _cdf(sorted_arr: list[float], x: float) -> float:
        # Count of observations ≤ x.
        lo, hi = 0, len(sorted_arr)
        while lo < hi:
            mid = (lo + hi) // 2
            if sorted_arr[mid] <= x:
                lo = mid + 1
            else:
                hi = mid
        return lo / len(sorted_arr)

    return max(abs(_cdf(e, x) - _cdf(p, x)) for x in all_x)


def _portfolio_returns(
    returns_by_symbol: dict[str, list[float]],
    weights_by_symbol: dict[str, float],
) -> list[float]:
    """Daily portfolio returns from a per-symbol return dict + fixed weights."""
    if not returns_by_symbol:
        return []
    n = min(len(rs) for rs in returns_by_symbol.values()) if returns_by_symbol else 0
    out: list[float] = []
    syms = list(returns_by_symbol.keys())
    for t in range(n):
        out.append(sum(weights_by_symbol[s] * returns_by_symbol[s][t] for s in syms))
    return out


def _project_window(
    in_sample_returns: list[float],
    out_horizon: int,
    sampler: str,
    num_simulations: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    """Project the next `out_horizon` days from `in_sample_returns` using
    the requested sampler. Self-contained (no dep on
    monte_carlo.run_monte_carlo) so each candidate model can be tested
    in isolation against the production student_t baseline.

    Supported samplers:
      - "student_t" / "default"  scaled Student-t with df=5 (production)
      - "garch"                  GARCH(1,1) variance recursion +
                                 standard-normal innovations
      - "garch_jump"             GARCH(1,1) + Merton Poisson jumps
      - "tcopula"                Univariate Student-t (df=5) directly.
                                 NOTE: t-copula is fundamentally a
                                 multivariate dependence model; this
                                 univariate harness can't measure tail
                                 *dependence*. Treated as a marginal
                                 sanity check here.
    """
    import random as _random
    rng = _random.Random(seed)
    if not in_sample_returns:
        return {"p5": 0.0, "p25": 0.0, "p50": 0.0, "p75": 0.0, "p95": 0.0,
                "max_dd_p5": 0.0}
    mu = sum(in_sample_returns) / len(in_sample_returns)
    var = sum((r - mu) ** 2 for r in in_sample_returns) / max(1, len(in_sample_returns) - 1)
    sigma = math.sqrt(var) if var > 0 else 0.0
    df = 5  # student-t df, matches production

    # Sampler-specific pre-fit.
    garch_params: dict[str, float] | None = None
    jump_params: dict[str, float] | None = None
    if sampler in ("garch", "garch_jump"):
        try:
            from .garch import fit_garch11
            garch_params = fit_garch11(in_sample_returns)
        except Exception:
            garch_params = None
    if sampler == "garch_jump":
        try:
            from .garch import fit_jump_params
            jump_params = fit_jump_params(in_sample_returns)
        except Exception:
            jump_params = None

    finals: list[float] = []
    max_dds: list[float] = []
    for _ in range(num_simulations):
        v = 1.0
        peak = 1.0
        max_dd = 0.0
        # Per-path GARCH state (only used when sampler is garch/garch_jump).
        sigma2_t = (
            garch_params["omega"]
            / max(1e-10, 1.0 - garch_params["alpha"] - garch_params["beta"])
            if garch_params else max(var, 1e-12)
        )
        for _d in range(out_horizon):
            if sampler in ("student_t", "default", "tcopula"):
                # Student-t draw: chi-squared scaling of N(0,1).
                chi2_sample = sum(rng.gauss(0, 1) ** 2 for _ in range(df))
                scale = (chi2_sample / df) ** 0.5 if chi2_sample > 0 else 1.0
                z = rng.gauss(0, 1) / scale
                ret = mu + sigma * z
            elif sampler in ("garch", "garch_jump") and garch_params is not None:
                sigma_t = math.sqrt(max(sigma2_t, 1e-12))
                z = rng.gauss(0, 1)
                ret = mu + sigma_t * z
                if sampler == "garch_jump" and jump_params is not None:
                    if rng.random() < jump_params["lambda_per_day"]:
                        ret += rng.gauss(jump_params["jump_mean"], jump_params["jump_std"])
                # Update GARCH variance state for next step.
                sigma2_t = (
                    garch_params["omega"]
                    + garch_params["alpha"] * ((ret - mu) ** 2)
                    + garch_params["beta"] * sigma2_t
                )
            else:
                # Unknown sampler or fit failed: fall back to Gaussian.
                ret = mu + sigma * rng.gauss(0, 1)

            v *= (1.0 + ret)
            if v > peak:
                peak = v
            dd = (v - peak) / peak if peak > 0 else 0.0
            if dd < max_dd:
                max_dd = dd
        finals.append(v - 1.0)
        max_dds.append(max_dd)

    finals.sort()
    max_dds.sort()

    def pct(arr: list[float], q: float) -> float:
        return arr[max(0, min(len(arr) - 1, int(q * len(arr))))]

    return {
        "p5": pct(finals, 0.05),
        "p25": pct(finals, 0.25),
        "p50": pct(finals, 0.50),
        "p75": pct(finals, 0.75),
        "p95": pct(finals, 0.95),
        "max_dd_p5": pct(max_dds, 0.05),  # worst 5% drawdown
    }


def backtest_mc_calibration(
    symbols: list[str],
    weights: list[float] | None = None,
    in_sample_days: int = 252,
    out_sample_days: int = 60,
    from_date: str = "2010-01-01",
    to_date: str = "2024-12-31",
    sampler: str = "student_t",
    step_days: int = 21,
    num_simulations: int = 1000,
) -> dict[str, Any]:
    """Run a rolling-window backtest of the Monte Carlo predicted bands
    against realized returns. See module docstring for output shape."""
    from ..db import get_engine
    if weights is None:
        weights = [1.0 / len(symbols)] * len(symbols)
    if abs(sum(weights) - 1.0) > 1e-3:
        s = sum(weights)
        weights = [w / s for w in weights]
    weights_by_symbol = {sym: w for sym, w in zip(symbols, weights)}

    eng = get_engine()
    series_by_symbol: dict[str, list[tuple[str, float]]] = {}
    with eng.connect() as conn:
        for sym in symbols:
            series_by_symbol[sym] = _load_close_history(conn, sym, from_date, to_date)

    # Bail if any symbol has too little data.
    if any(len(s) < in_sample_days + out_sample_days + 20 for s in series_by_symbol.values()):
        return {
            "ok": False,
            "error": "Insufficient history for one or more symbols",
            "missing": {
                sym: len(s) for sym, s in series_by_symbol.items()
                if len(s) < in_sample_days + out_sample_days + 20
            },
        }

    dates, ret_by_sym = _aligned_returns_grid(series_by_symbol)
    if not ret_by_sym:
        return {"ok": False, "error": "No overlapping date axis"}

    # Synthesize daily portfolio returns at fixed weights.
    port_rets = _portfolio_returns(ret_by_sym, weights_by_symbol)
    n_total = len(port_rets)

    # Walk forward in step_days increments.
    results: list[dict[str, float]] = []
    realized: list[float] = []
    realized_dds: list[float] = []
    pred_p50s: list[float] = []
    p5_breaches = 0
    p95_breaches = 0
    inside_50 = 0
    max_dd_covered = 0
    p_idx = in_sample_days
    while p_idx + out_sample_days <= n_total:
        in_sample = port_rets[p_idx - in_sample_days:p_idx]
        out_sample = port_rets[p_idx:p_idx + out_sample_days]
        actual_return = math.prod(1 + r for r in out_sample) - 1.0
        # Realized max DD over out-of-sample window.
        v = 1.0
        peak = 1.0
        actual_dd = 0.0
        for r in out_sample:
            v *= (1 + r)
            if v > peak:
                peak = v
            dd = (v - peak) / peak if peak > 0 else 0
            if dd < actual_dd:
                actual_dd = dd

        proj = _project_window(
            in_sample, out_sample_days, sampler,
            num_simulations=num_simulations,
            seed=p_idx,  # vary seed per window
        )
        results.append(proj)
        realized.append(actual_return)
        realized_dds.append(actual_dd)
        pred_p50s.append(proj["p50"])
        if actual_return < proj["p5"]:
            p5_breaches += 1
        if actual_return > proj["p95"]:
            p95_breaches += 1
        if proj["p25"] <= actual_return <= proj["p75"]:
            inside_50 += 1
        if proj["max_dd_p5"] <= actual_dd:
            max_dd_covered += 1
        p_idx += step_days

    n = len(results)
    if n == 0:
        return {"ok": False, "error": "No windows produced"}

    # Predicted distribution (median across windows of P5/P50/P95 used as proxy).
    median_predictions = sorted(p["p50"] for p in results)
    ks = _ks_statistic(realized, median_predictions)

    return {
        "ok": True,
        "sampler": sampler,
        "in_sample_days": in_sample_days,
        "out_sample_days": out_sample_days,
        "windows": n,
        "hit_rate_p5": round(p5_breaches / n, 4),
        "hit_rate_p95": round(p95_breaches / n, 4),
        "hit_rate_inside_50": round(inside_50 / n, 4),
        "max_dd_coverage": round(max_dd_covered / n, 4),
        "mean_realized_return": round(sum(realized) / n, 4),
        "mean_predicted_p50": round(sum(pred_p50s) / n, 4),
        "ks_statistic": round(ks, 4),
    }
