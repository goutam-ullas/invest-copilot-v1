"""
Monte Carlo Portfolio Simulation Engine.

Generates N correlated random return paths over T days using Cholesky decomposition
of the historical correlation matrix. Shows the range of portfolio outcomes —
probability cones, drawdown distributions, and loss probabilities.

This is the kind of analysis that Bloomberg PORT does and no retail tool offers.
"""
from __future__ import annotations

import logging
import math
import os
import random
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MC_ENABLED = os.getenv("MONTE_CARLO_ENABLED", "1").lower() in ("1", "true", "yes")
MC_DEFAULT_SIMS = int(os.getenv("MC_DEFAULT_SIMS", "5000"))
MC_T_DIST_DF = int(os.getenv("MC_T_DIST_DF", "5"))  # Student-t degrees of freedom for fat tails
MC_DEFAULT_HORIZON = int(os.getenv("MC_DEFAULT_HORIZON", "126"))  # ~6 months
MC_LOOKBACK_DAYS = int(os.getenv("MC_LOOKBACK_DAYS", "252"))


def run_monte_carlo(
    user_id: str,
    horizon_days: int = MC_DEFAULT_HORIZON,
    num_simulations: int = MC_DEFAULT_SIMS,
    confidence_level: float = 0.95,
) -> dict[str, Any]:
    """
    Run Monte Carlo simulation on the user's portfolio.

    Returns probability distribution of portfolio value over the horizon,
    including percentile paths, drawdown stats, and loss probability.
    """
    if not MC_ENABLED:
        return {"ok": False, "error": "Monte Carlo simulation disabled"}

    try:
        eng = get_engine()

        # 1. Get user holdings with weights
        with eng.connect() as conn:
            holdings = conn.execute(text("""
                SELECT symbol, mkt_value, qty
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND symbol IS NOT NULL
                  AND mkt_value > 0
            """), {"uid": user_id}).fetchall()

        if not holdings:
            return {"ok": False, "error": "No holdings found"}

        symbols = [r[0] for r in holdings]
        values = [float(r[1]) for r in holdings]
        total_value = sum(values)
        weights = [v / total_value for v in values]

        # 2. Get daily returns for each holding
        returns_by_symbol = _fetch_daily_returns(symbols, MC_LOOKBACK_DAYS)

        # Filter to symbols with sufficient data
        valid_symbols = []
        valid_weights = []
        valid_returns = []
        for sym, w in zip(symbols, weights):
            rets = returns_by_symbol.get(sym, [])
            if len(rets) >= 60:  # need at least 60 days
                valid_symbols.append(sym)
                valid_weights.append(w)
                valid_returns.append(rets)

        if not valid_symbols:
            return {"ok": False, "error": "Insufficient price history for simulation"}

        # Renormalize weights
        w_sum = sum(valid_weights)
        valid_weights = [w / w_sum for w in valid_weights]

        # 3. Compute mean returns and covariance matrix
        n_assets = len(valid_symbols)
        min_len = min(len(r) for r in valid_returns)
        # Align returns to same length (most recent days)
        aligned = [r[-min_len:] for r in valid_returns]

        means = [sum(r) / len(r) for r in aligned]
        cov = _compute_covariance(aligned)

        # 4. Cholesky decomposition for correlated random generation
        chol = _cholesky(cov)
        if chol is None:
            # Fallback: use diagonal (independent) if Cholesky fails
            log.warning("Cholesky decomposition failed, using independent returns")
            chol = [[0.0] * n_assets for _ in range(n_assets)]
            for i in range(n_assets):
                chol[i][i] = math.sqrt(cov[i][i]) if cov[i][i] > 0 else 0.01

        # 5. Run simulations
        random.seed(42)  # reproducible
        all_final_values = []
        all_max_drawdowns = []
        percentile_paths: list[list[float]] = []  # store a few sample paths

        for sim in range(num_simulations):
            portfolio_values = [total_value]
            peak = total_value
            max_dd = 0.0

            for day in range(horizon_days):
                # Generate correlated random returns using Student-t (fat tails)
                # t-distribution with 5 df captures the excess kurtosis (~3-5) seen in equity returns
                # chi2 variate for scaling: if X ~ N(0,1) and V ~ chi2(df), then X/sqrt(V/df) ~ t(df)
                chi2_sample = sum(random.gauss(0, 1) ** 2 for _ in range(MC_T_DIST_DF))
                t_scale = (chi2_sample / MC_T_DIST_DF) ** 0.5 if chi2_sample > 0 else 1.0
                z = [random.gauss(0, 1) / t_scale for _ in range(n_assets)]
                correlated = [0.0] * n_assets
                for i in range(n_assets):
                    for j in range(i + 1):
                        correlated[i] += chol[i][j] * z[j]

                # Daily portfolio return
                daily_return = 0.0
                for i in range(n_assets):
                    asset_return = means[i] + correlated[i]
                    daily_return += valid_weights[i] * asset_return

                new_value = portfolio_values[-1] * (1 + daily_return)
                portfolio_values.append(new_value)

                if new_value > peak:
                    peak = new_value
                dd = (new_value - peak) / peak if peak > 0 else 0
                if dd < max_dd:
                    max_dd = dd

            all_final_values.append(portfolio_values[-1])
            all_max_drawdowns.append(max_dd)

            # Store sample paths for charting (every 200th + first/last)
            if sim % 200 == 0 or sim == num_simulations - 1:
                # Downsample to ~20 points for chart
                step = max(1, len(portfolio_values) // 20)
                percentile_paths.append(portfolio_values[::step])

        # 6. Compute statistics
        all_final_values.sort()
        all_max_drawdowns.sort()

        p5_idx = int(0.05 * num_simulations)
        p25_idx = int(0.25 * num_simulations)
        p50_idx = int(0.50 * num_simulations)
        p75_idx = int(0.75 * num_simulations)
        p95_idx = int(0.95 * num_simulations)

        returns = [(v / total_value - 1) for v in all_final_values]
        prob_loss = sum(1 for r in returns if r < 0) / num_simulations

        return {
            "ok": True,
            "type": "monte_carlo",
            "horizon_days": horizon_days,
            "simulations": num_simulations,
            "current_value": round(total_value, 2),
            "symbols_simulated": len(valid_symbols),
            "total_holdings": len(symbols),
            # Value distribution
            "median_value": round(all_final_values[p50_idx], 2),
            "p5_value": round(all_final_values[p5_idx], 2),
            "p25_value": round(all_final_values[p25_idx], 2),
            "p75_value": round(all_final_values[p75_idx], 2),
            "p95_value": round(all_final_values[p95_idx], 2),
            "mean_value": round(sum(all_final_values) / num_simulations, 2),
            # Return distribution
            "median_return_pct": round(returns[p50_idx] * 100, 1),
            "p5_return_pct": round(returns[p5_idx] * 100, 1),
            "p95_return_pct": round(returns[p95_idx] * 100, 1),
            # Risk metrics
            "prob_loss": round(prob_loss, 3),
            "max_drawdown_median": round(all_max_drawdowns[p50_idx] * 100, 1),
            "max_drawdown_p5": round(all_max_drawdowns[p5_idx] * 100, 1),  # worst 5%
            # Sample paths for charting
            "sample_paths": percentile_paths[:5],
            "run_ts": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        log.exception("Monte Carlo simulation failed: %s", e)
        return {"ok": False, "error": str(e)}


def _fetch_daily_returns(symbols: list[str], lookback_days: int) -> dict[str, list[float]]:
    """Fetch daily returns from market_price_daily."""
    eng = get_engine()
    returns_by_symbol: dict[str, list[float]] = {}

    with eng.connect() as conn:
        for sym in symbols:
            rows = conn.execute(text("""
                SELECT close FROM market_price_daily
                WHERE symbol = :sym AND region = 'us'
                ORDER BY ts DESC
                LIMIT :n
            """), {"sym": sym, "n": lookback_days + 1}).fetchall()

            if len(rows) < 2:
                continue

            # Rows are newest-first, reverse for chronological
            prices = [float(r[0]) for r in reversed(rows) if r[0] and float(r[0]) > 0]
            if len(prices) < 2:
                continue

            rets = []
            for i in range(1, len(prices)):
                if prices[i - 1] > 0:
                    rets.append((prices[i] - prices[i - 1]) / prices[i - 1])
            returns_by_symbol[sym] = rets

    return returns_by_symbol


def _compute_covariance(returns: list[list[float]]) -> list[list[float]]:
    """Compute covariance matrix from aligned return series."""
    n = len(returns)
    T = len(returns[0])

    means = [sum(r) / T for r in returns]
    cov = [[0.0] * n for _ in range(n)]

    for i in range(n):
        for j in range(i, n):
            s = 0.0
            for t in range(T):
                s += (returns[i][t] - means[i]) * (returns[j][t] - means[j])
            cov[i][j] = s / (T - 1)
            cov[j][i] = cov[i][j]

    return cov


def _cholesky(matrix: list[list[float]]) -> list[list[float]] | None:
    """Cholesky decomposition (lower triangular). Returns None if not positive definite."""
    n = len(matrix)
    L = [[0.0] * n for _ in range(n)]

    try:
        for i in range(n):
            for j in range(i + 1):
                s = sum(L[i][k] * L[j][k] for k in range(j))
                if i == j:
                    val = matrix[i][i] - s
                    if val <= 0:
                        # Not positive definite — add small regularization
                        val = max(val + 1e-8, 1e-8)
                    L[i][j] = math.sqrt(val)
                else:
                    L[i][j] = (matrix[i][j] - s) / L[j][j] if L[j][j] != 0 else 0
        return L
    except (ValueError, ZeroDivisionError):
        return None
