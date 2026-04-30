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

# Phase 7.55-C1: GARCH(1,1) volatility clustering + Merton jump diffusion.
# Both default OFF until validation harness (C3) confirms each improves
# calibration vs the production Student-t baseline. Flag flip is a
# one-line env change.
MC_GARCH_ENABLED = os.getenv("MC_GARCH_ENABLED", "0").lower() in ("1", "true", "yes")
MC_JUMP_ENABLED = os.getenv("MC_JUMP_ENABLED", "0").lower() in ("1", "true", "yes")
# Phase 7.55-C2: t-copula joint sampling. Captures cross-asset tail
# dependence (ρ → 1 in crashes) that Cholesky+Student-t alone misses.
MC_TCOPULA_ENABLED = os.getenv("MC_TCOPULA_ENABLED", "0").lower() in ("1", "true", "yes")
MC_TCOPULA_DF = int(os.getenv("MC_TCOPULA_DF", "5"))

# Phase 7.41 — blend historical-mean drift with scenario-weighted drift
# from analyst_research (when available). 0.0 = pure historical (legacy
# behavior); 1.0 = pure research; 0.7 biases toward research but lets
# history anchor the simulation when scenarios are extreme. Configurable
# via env so we can A/B without a redeploy.
MC_RESEARCH_WEIGHT = float(os.getenv("MC_RESEARCH_WEIGHT", "0.7"))


def run_monte_carlo(
    user_id: str,
    horizon_days: int = MC_DEFAULT_HORIZON,
    num_simulations: int = MC_DEFAULT_SIMS,
    confidence_level: float = 0.95,
    use_research: bool = True,
    overlay: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Run Monte Carlo simulation on the user's portfolio.

    Returns probability distribution of portfolio value over the horizon,
    including percentile paths, drawdown stats, and loss probability.

    Phase 7.55-E4: `overlay = {swap_pct, target_symbol}` enables a
    counterfactual rebalance — each existing position is scaled to
    (1 - swap_pct), the freed weight goes to a new synthetic position
    in `target_symbol`. Mirrors the same overlay shape used by
    historical_replay (Phase 7.55-B2). Useful for "what would my
    Monte Carlo distribution look like with 30% bonds?" questions.
    """
    if not MC_ENABLED:
        return {"ok": False, "error": "Monte Carlo simulation disabled"}

    try:
        eng = get_engine()

        # 1. Get user holdings with weights.
        #
        # Phase HH2 — JOIN market_price_daily so CSV-imported portfolios
        # (where pp.mkt_value / pp.mkt_price are NULL or 0) compute
        # mkt_value via qty × latest_price. Without this fallback, MC
        # filtered to `mkt_value > 0` and returned zero rows on the
        # SAME portfolio that stress_test reads cleanly. Mirrors the
        # stress_test query in copilot_tools.py:_stress_test (lines 502-530).
        with eng.connect() as conn:
            holdings = conn.execute(text("""
                WITH latest_price AS (
                    SELECT p.symbol, p.close
                    FROM market_price_daily p
                    JOIN (
                        SELECT symbol, MAX(ts) AS max_ts
                        FROM market_price_daily
                        WHERE region = 'us'
                        GROUP BY symbol
                    ) latest ON latest.symbol = p.symbol AND latest.max_ts = p.ts
                    WHERE p.region = 'us'
                )
                SELECT
                    pp.symbol,
                    COALESCE(
                        NULLIF(pp.mkt_value, 0.0),
                        pp.qty * COALESCE(NULLIF(pp.mkt_price, 0.0), lp.close, 0.0),
                        0.0
                    ) AS mkt_value,
                    pp.qty
                FROM portfolio_positions pp
                LEFT JOIN latest_price lp ON UPPER(lp.symbol) = UPPER(pp.symbol)
                WHERE (pp.user_id = :uid OR pp.user_id IS NULL)
                  AND pp.symbol IS NOT NULL
            """), {"uid": user_id}).fetchall()

        # Filter out rows where mkt_value resolves to 0 (truly empty position).
        holdings = [r for r in holdings if r[1] and float(r[1]) > 0]
        if not holdings:
            return {"ok": False, "error": "No holdings found"}

        symbols = [r[0] for r in holdings]
        values = [float(r[1]) for r in holdings]
        total_value = sum(values)
        weights = [v / total_value for v in values]

        # Phase 7.55-E4: apply counterfactual rebalance overlay BEFORE
        # the daily-returns fetch so the target symbol gets pulled in
        # the same vendor round-trip as the existing holdings.
        overlay_meta: dict[str, Any] | None = None
        if overlay:
            try:
                swap_pct = float(overlay.get("swap_pct") or 0.0)
                target_symbol = str(overlay.get("target_symbol") or "").upper().strip()
            except (TypeError, ValueError):
                swap_pct, target_symbol = 0.0, ""
            if 0.0 < swap_pct <= 1.0 and target_symbol:
                # Scale existing weights by (1 - swap_pct), inject target
                # symbol with the freed weight (or merge with existing).
                scaled_weights = [w * (1.0 - swap_pct) for w in weights]
                if target_symbol in symbols:
                    idx = symbols.index(target_symbol)
                    scaled_weights[idx] += swap_pct
                    symbols_eff = symbols
                    weights = scaled_weights
                else:
                    symbols_eff = list(symbols) + [target_symbol]
                    weights = scaled_weights + [swap_pct]
                symbols = symbols_eff
                overlay_meta = {
                    "applied": True,
                    "swap_pct": round(swap_pct * 100, 1),
                    "target_symbol": target_symbol,
                }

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

        # Historical means (per-symbol daily avg return).
        hist_means = [sum(r) / len(r) for r in aligned]

        # Phase 7.41 — fold in scenario-weighted research drift. When a
        # holding has a probability-weighted expected annual return from
        # research, blend it with the historical mean via MC_RESEARCH_WEIGHT.
        # Rationale: pure historical drift is backward-looking and ignores
        # Dawo's own forward view on the holding; 100% research drift
        # is too aggressive when a single research run is wrong. A
        # 70/30 research/historical blend preserves the forward signal
        # while anchoring on realized volatility.
        research_drifts: list[dict[str, Any]] = []
        if use_research:
            try:
                from .portfolio_research_signals import fetch_research_signals
                signals = fetch_research_signals(valid_symbols)
            except Exception as rs_err:
                log.warning("MC: research signal load failed (non-blocking): %s", rs_err)
                signals = {}
            means = []
            for sym, hist_mu in zip(valid_symbols, hist_means):
                sig = signals.get(sym.upper())
                drift_source = "historical"
                effective_mu = hist_mu
                research_mu_daily: float | None = None
                if sig and sig.has_research and sig.scenario_expected_return_annual is not None:
                    # Convert annualized return → daily log-normal drift.
                    # 252 trading days/year. Use continuous compounding:
                    # daily_mu = ln(1 + annual) / 252 when annual > -1.
                    annual = sig.scenario_expected_return_annual
                    try:
                        if annual > -1:
                            research_mu_daily = math.log(1.0 + annual) / 252.0
                    except (ValueError, OverflowError):
                        research_mu_daily = None
                    if research_mu_daily is not None and math.isfinite(research_mu_daily):
                        blended = (
                            MC_RESEARCH_WEIGHT * research_mu_daily
                            + (1.0 - MC_RESEARCH_WEIGHT) * hist_mu
                        )
                        effective_mu = blended
                        drift_source = "scenario_weighted"
                means.append(effective_mu)
                research_drifts.append({
                    "symbol": sym,
                    "historical_daily_mu": round(hist_mu, 6),
                    "research_daily_mu": (
                        round(research_mu_daily, 6) if research_mu_daily is not None else None
                    ),
                    "effective_daily_mu": round(effective_mu, 6),
                    "drift_source": drift_source,
                })
        else:
            means = hist_means

        cov = _compute_covariance(aligned)

        # 4. Cholesky decomposition for correlated random generation.
        # Cholesky is computed on the CORRELATION matrix (not covariance)
        # when GARCH is enabled, because per-asset volatility scaling is
        # applied via the GARCH variance state inside the simulation
        # loop. With GARCH off, the Cholesky-of-covariance pathway used
        # historically is preserved.
        if MC_GARCH_ENABLED:
            corr = _cov_to_corr(cov)
            chol = _cholesky(corr) or _diag_cholesky(corr)
        else:
            chol = _cholesky(cov)
        if chol is None:
            # Fallback: use diagonal (independent) if Cholesky fails
            log.warning("Cholesky decomposition failed, using independent returns")
            chol = [[0.0] * n_assets for _ in range(n_assets)]
            for i in range(n_assets):
                chol[i][i] = math.sqrt(cov[i][i]) if cov[i][i] > 0 else 0.01

        # Phase 7.55-C1: per-asset GARCH(1,1) + Merton jump params.
        # Fit once per asset before the sim loop. Falls back to
        # constant-variance + no-jumps when fits don't converge.
        # Phase 7.55-D-followup: per-asset jump drift compensator
        # (Merton). Cancels the negative-skew bias jumps would
        # otherwise inject when jump_mean is non-zero (jumps centered
        # at the empirical bear-day mean would shift predicted P50
        # below realized).
        garch_params: list[dict[str, Any]] = []
        jump_drift_offsets: list[float] = []
        if MC_GARCH_ENABLED or MC_JUMP_ENABLED:
            try:
                from .garch import fit_garch_jump_params
                for ret_series in aligned:
                    p = fit_garch_jump_params(ret_series)
                    garch_params.append(p)
                    jump_drift_offsets.append(
                        -p.get("lambda_per_day", 0.0) * p.get("jump_mean", 0.0)
                        if MC_JUMP_ENABLED else 0.0
                    )
            except Exception as g_err:
                log.warning("garch fit failed (falling back to student-t): %s", g_err)
                garch_params = []
                jump_drift_offsets = []

        # 5. Run simulations
        random.seed(42)  # reproducible
        all_final_values = []
        all_max_drawdowns = []
        percentile_paths: list[list[float]] = []  # store a few sample paths

        # When GARCH is on, the Cholesky above is over the CORRELATION
        # matrix and we need per-asset starting variance to seed each
        # path's volatility recursion.
        garch_active = MC_GARCH_ENABLED and len(garch_params) == n_assets
        jump_active = MC_JUMP_ENABLED and len(garch_params) == n_assets
        starting_sigma2 = (
            [
                garch_params[i].get("omega", 0.0001) /
                max(1e-10, 1.0 - garch_params[i].get("alpha", 0.0)
                    - garch_params[i].get("beta", 0.0))
                for i in range(n_assets)
            ]
            if garch_active else
            [cov[i][i] if cov[i][i] > 0 else 1e-6 for i in range(n_assets)]
        )

        for sim in range(num_simulations):
            portfolio_values = [total_value]
            peak = total_value
            max_dd = 0.0

            # Per-asset state for this path.
            sigma2_state = list(starting_sigma2)
            last_returns = [0.0] * n_assets

            for day in range(horizon_days):
                # Phase 7.55-C1+C2: shock generation tier hierarchy.
                # 1) MC_TCOPULA_ENABLED: t-copula joint draw with
                #    standard-normal marginals (preserves tail dependence)
                # 2) Otherwise: scaled Student-t (legacy fat-tail path)
                # GARCH scales per-asset by σ_t in the inner loop below.
                if MC_TCOPULA_ENABLED:
                    correlated = _tcopula_shock(chol, MC_TCOPULA_DF)
                else:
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
                    if garch_active:
                        sigma_t = math.sqrt(max(sigma2_state[i], 1e-12))
                        innovation = sigma_t * correlated[i]
                    else:
                        innovation = correlated[i]
                    # Merton compensator: when jumps are active, subtract
                    # λ·E[J] from drift so unconditional expected return
                    # stays at means[i] regardless of jump skew.
                    drift_offset = (
                        jump_drift_offsets[i]
                        if jump_active and i < len(jump_drift_offsets)
                        else 0.0
                    )
                    asset_return = means[i] + drift_offset + innovation
                    if jump_active:
                        gp = garch_params[i]
                        if random.random() < gp.get("lambda_per_day", 0.0):
                            asset_return += random.gauss(
                                gp.get("jump_mean", 0.0),
                                gp.get("jump_std", 0.0),
                            )
                    daily_return += valid_weights[i] * asset_return
                    if garch_active:
                        # Update GARCH state for next step.
                        sigma2_state[i] = (
                            garch_params[i]["omega"]
                            + garch_params[i]["alpha"] * (asset_return - means[i]) ** 2
                            + garch_params[i]["beta"] * sigma2_state[i]
                        )
                        last_returns[i] = asset_return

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

        # Phase 7.55-C1: surface which sampler was actually used so the
        # frontend can render a small methodology badge.
        methodology_models: list[str] = []
        if MC_TCOPULA_ENABLED:
            methodology_models.append("t_copula")
        else:
            methodology_models.append("student_t")
        if garch_active:
            methodology_models.append("garch11")
        if jump_active:
            methodology_models.append("merton_jump")

        return {
            "ok": True,
            "type": "monte_carlo",
            "horizon_days": horizon_days,
            "simulations": num_simulations,
            "current_value": round(total_value, 2),
            "symbols_simulated": len(valid_symbols),
            "models": methodology_models,
            "overlay": overlay_meta,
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
            # Phase 7.41 — per-symbol drift provenance. When scenario-weighted
            # research drift is available it blends at MC_RESEARCH_WEIGHT
            # (default 70% research / 30% historical). Surfaces whether a
            # given holding's forward mean comes from research or from
            # pure historical averaging; helpful for debugging distribution
            # asymmetry and for the advisor's narrative.
            "drift_provenance": research_drifts if use_research else [],
            "research_weight": MC_RESEARCH_WEIGHT if use_research else 0.0,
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


def _cov_to_corr(cov: list[list[float]]) -> list[list[float]]:
    """Convert a covariance matrix to a correlation matrix. Used by the
    GARCH path so per-asset variance scaling can be applied separately
    inside the simulation loop."""
    n = len(cov)
    sigmas = [math.sqrt(cov[i][i]) if cov[i][i] > 0 else 0.0 for i in range(n)]
    corr = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            denom = sigmas[i] * sigmas[j]
            corr[i][j] = (cov[i][j] / denom) if denom > 0 else (1.0 if i == j else 0.0)
        corr[i][i] = 1.0
    return corr


def _diag_cholesky(matrix: list[list[float]]) -> list[list[float]]:
    """Identity-style fallback when Cholesky fails on a correlation matrix."""
    n = len(matrix)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        L[i][i] = 1.0
    return L


def _tcopula_shock(chol: list[list[float]], df: int) -> list[float]:
    """Wrapper around the t-copula sampler so the simulation hot loop
    stays compact. Falls back to a Cholesky-of-correlation Gaussian if
    the copula module isn't importable for any reason."""
    try:
        from .copula import tcopula_sample
        return tcopula_sample(chol, df)
    except Exception:
        n = len(chol)
        z = [random.gauss(0, 1) for _ in range(n)]
        out = [0.0] * n
        for i in range(n):
            s = 0.0
            for j in range(i + 1):
                s += chol[i][j] * z[j]
            out[i] = s
        return out
