"""Portfolio Strategy Engine — Professional-grade portfolio construction.

Orchestrates existing engines into a unified 7-step pipeline:
  1. DIAGNOSE  → risk profile, factor exposures, concentration, gaps
  2. SIZE      → target weights (conviction × 1/vol, capped)
  3. QUALITY   → rank holdings vs sector alternatives → propose swaps
  4. ALIGN     → check portfolio vs goal profiles → identify gaps
  5. SYNTHESIZE→ LLM validates swaps, sequences trades, adds judgment (agentic)
  6. CONSTRUCT → dollar-amount trades including SWAPs
  7. MONITOR   → drift alerts, regime vulnerability

Same pipeline for every user. Parameters (goals, risk tolerance, cap) differ.
Steps 1-4, 6-7 are deterministic. Step 5 is agentic (Haiku LLM).
"""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Tunables ──────────────────────────────────────────────────────────────────
MAX_POSITION_PCT = float(os.getenv("STRATEGY_MAX_POSITION_PCT", "0.10"))
MAX_SECTOR_PCT = float(os.getenv("STRATEGY_MAX_SECTOR_PCT", "0.25"))
MIN_TRADE_DELTA_PCT = float(os.getenv("STRATEGY_MIN_TRADE_DELTA_PCT", "0.01"))
MAX_NEW_POSITION_PCT = float(os.getenv("STRATEGY_MAX_NEW_POSITION_PCT", "0.05"))
MAX_TRADES = int(os.getenv("STRATEGY_MAX_TRADES", "15"))
STRATEGY_QUALITY_ENABLED = os.getenv("STRATEGY_QUALITY_ENABLED", "1").lower() in ("1", "true", "yes")
STRATEGY_GOALS_ENABLED = os.getenv("STRATEGY_GOALS_ENABLED", "1").lower() in ("1", "true", "yes")
STRATEGY_SYNTH_ENABLED = os.getenv("STRATEGY_SYNTH_ENABLED", "1").lower() in ("1", "true", "yes")
STRATEGY_SYNTH_MODEL = os.getenv("STRATEGY_SYNTH_MODEL", "claude-sonnet-4-6")
MIN_SWAP_COMPOSITE_DELTA = float(os.getenv("STRATEGY_MIN_SWAP_DELTA", "20.0"))
MAX_SWAPS = int(os.getenv("STRATEGY_MAX_SWAPS", "5"))
STRATEGY_DEBATE_SCORING = os.getenv("STRATEGY_DEBATE_SCORING", "1").lower() in ("1", "true", "yes")


def _safe_float(v: Any) -> float:
    try:
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


# ── Step 1: DIAGNOSE ──────────────────────────────────────────────────────────

def _diagnose(user_id: str, region: str = "us") -> dict:
    """Assemble portfolio diagnosis from existing engines."""
    xray_result: dict = {"ok": False}
    risk_result: dict = {}
    factor_result: dict = {}
    goals: list = []

    # Use lightweight xray — skip slow full computation, just get concentration + sectors
    try:
        from .coverage_slots import diagnose_portfolio_gaps
        gaps_result = diagnose_portfolio_gaps(user_id, region=region)
        xray_result = {"ok": True, "xray": {
            "concentration": {
                "hhi": gaps_result.get("concentration_hhi", 0),
                "position_count": len(gaps_result.get("held_symbols", [])),
            },
            "missing_sectors": gaps_result.get("missing_sectors", []),
            "risk_flags": [],
        }}
    except Exception as e:
        log.warning("strategy diagnose: gaps failed: %s", e)
        try:
            from .portfolio_xray import compute_portfolio_xray
            xray_result = compute_portfolio_xray(user_id, region=region)
        except Exception as e2:
            log.warning("strategy diagnose: xray failed: %s", e2)

    # Skip slow risk analytics for strategy — use factor tilts instead
    risk_result: dict = {}

    try:
        from .factor_exposure import fetch_factor_exposure
        factor_result = fetch_factor_exposure(account_id="default") or {}
    except Exception as e:
        log.warning("strategy diagnose: factors failed: %s", e)

    try:
        from .investment_goals import fetch_goals
        goals_result = fetch_goals(user_id)
        goals = goals_result.get("goals", []) if isinstance(goals_result, dict) else []
    except Exception:
        pass

    xray = xray_result.get("xray") or {}
    concentration = xray.get("concentration", {})
    tilts = factor_result.get("tilts_json") or {}

    # Get total portfolio value from holdings (xray may not include it)
    total_value = 0.0
    try:
        from .coverage_slots import get_user_holdings_by_weight
        _holdings = get_user_holdings_by_weight(user_id, region=region)
        total_value = sum(h.get("mkt_value") or 0 for h in _holdings)
    except Exception:
        pass

    # ── Compute health pillar scores (0-100) ──────────────────────
    # Prefer look-through HHI (ETF decomposition) over raw position HHI
    _lt_conc = concentration.get("look_through") or {}
    hhi = _lt_conc.get("effective_hhi") or concentration.get("hhi", 0)
    concentration_score = max(0, min(100, 100 - int(hhi / 40)))  # HHI 0→100, 4000→0

    missing_sectors = xray.get("missing_sectors", [])
    n_sectors = len(xray.get("sector_weights", [])) if isinstance(xray.get("sector_weights"), list) else 0
    diversification_score = max(0, min(100, int((1 - len(missing_sectors) / 11) * 80) + min(20, n_sectors * 4)))

    # Risk score: penalise high beta, regime vulnerability
    beta_val = _safe_float(
        tilts.get("beta", {}).get("portfolio") if isinstance(tilts.get("beta"), dict) else tilts.get("beta")
    ) or 1.0
    regime_vulns = _assess_regime_vulnerability(tilts)
    regime_penalty = sum(20 if v.get("exposure") == "high" else 8 if v.get("exposure") == "moderate" else 0
                        for v in regime_vulns)
    risk_score = max(0, min(100, 100 - abs(int((beta_val - 1.0) * 60)) - regime_penalty))

    # Quality score placeholder — will be enriched when holdings are available
    quality_score = 70  # default, updated below with actual conviction data

    # Goal alignment score — computed fully in step 4, use placeholder
    goal_alignment_avg = 0

    pillar_scores = {
        "concentration": concentration_score,
        "quality": quality_score,
        "risk": risk_score,
        "diversification": diversification_score,
        "goal_alignment": goal_alignment_avg,
        "composite": 0,  # computed after all pillars are final
    }

    return {
        "portfolio_value": total_value,
        "position_count": concentration.get("position_count", 0),
        "concentration": concentration,
        "sector_weights": xray.get("sector_weights", []),
        "sector_gaps": missing_sectors,
        "factor_tilts": tilts,
        "risk_profile": {
            "var_95": risk_result.get("portfolio_var_95"),
            "cvar_95": risk_result.get("portfolio_cvar_95"),
            "diversification_ratio": risk_result.get("diversification_ratio"),
        },
        "risk_flags": xray.get("risk_flags", []),
        "goals": goals,
        "regime_vulnerability": regime_vulns,
        "pillar_scores": pillar_scores,
        "_xray": xray,
        "_risk": risk_result,
    }


# ── Step 2: TARGET WEIGHTS ────────────────────────────────────────────────────

def _get_conviction(symbol: str) -> float:
    """Get latest analyst conviction for a symbol (0-100). Returns 50 if unknown."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT conviction FROM analyst_rankings "
                "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": symbol}).fetchone()
            return float(row[0]) if row and row[0] else 50.0
    except Exception:
        return 50.0


def _get_volatility(symbol: str) -> float:
    """Get 1-year annualized volatility for a symbol. Returns 0.30 if unknown."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT vol_1y FROM screen_results "
                "WHERE symbol = :sym AND vol_1y IS NOT NULL "
                "ORDER BY run_ts DESC LIMIT 1"
            ), {"sym": symbol}).fetchone()
            return float(row[0]) if row and row[0] and float(row[0]) > 0 else 0.30
    except Exception:
        return 0.30


def _compute_target_weights(
    holdings: list[dict],
    risk: dict,
    goals: list,
    max_position_pct: float = MAX_POSITION_PCT,
    max_sector_pct: float = MAX_SECTOR_PCT,
) -> list[dict]:
    """
    Correlation-aware position sizing using risk parity + conviction tilts.

    Formula:
      1. Compute vol + correlation matrix for all holdings
      2. Base weights = inverse-vol (risk parity lite)
      3. Tilt by conviction: weight *= (conviction/50)^alpha
      4. Tilt by goals: boost positions matching user's investment objective
      5. Apply stressed correlation floor (min 0.6 for any pair)
      6. Enforce soft/hard constraints via iterative capping
      7. Normalize to sum to 100%

    Falls back to simple conviction/vol formula if correlation matrix unavailable.
    """
    if not holdings:
        return []

    symbols = [h["symbol"] for h in holdings if h.get("symbol")]
    if not symbols:
        return holdings

    # ── Step 1: Compute volatilities + correlation matrix ────────────
    vols: dict[str, float] = {}
    corr_matrix: dict[tuple[str, str], float] | None = None

    try:
        from .risk_budget import compute_volatility, compute_correlation_matrix
        eng = get_engine()
        with eng.connect() as conn:
            for sym in symbols:
                v = compute_volatility(sym, conn)
                vols[sym] = v if v is not None else 0.30

            if len(symbols) >= 2:
                corr_matrix = compute_correlation_matrix(symbols, conn)
    except Exception as e:
        log.warning("strategy: correlation computation failed, using fallback: %s", e)

    use_correlation = corr_matrix is not None and len(corr_matrix) > 0

    # ── Step 2: Base weights (inverse-vol, risk parity lite) ─────────
    for h in holdings:
        sym = h.get("symbol", "")
        vol = vols.get(sym) or _safe_float(h.get("volatility")) or 0.30
        h["volatility"] = vol
        # Phase 7.52 — keep h["conviction"] as-is (may be None for
        # under-covered symbols, which signals the UI to hide the badge).
        # Internal weight math uses a local fallback below.

        # Inverse vol: lower vol → higher base weight
        h["raw_weight"] = 1.0 / max(vol, 0.05)

    # ── Step 3: Conviction tilt ──────────────────────────────────────
    CONVICTION_ALPHA = 0.5  # 0 = pure risk parity, 1 = strong conviction tilt
    for h in holdings:
        # Local fallback to 50 for the tilt math; doesn't overwrite
        # h["conviction"] which the UI reads to decide badge visibility.
        conv = _safe_float(h.get("conviction")) or 50.0
        tilt = (conv / 50.0) ** CONVICTION_ALPHA
        h["raw_weight"] *= tilt

    # ── Step 4: Goal-aware tilts ─────────────────────────────────────
    goal_type = None
    if goals:
        for g in goals:
            gt = (g.get("goal_type") or g.get("type") or "").lower()
            if gt in GOAL_PROFILES:
                goal_type = gt
                break

    if goal_type == "income":
        for h in holdings:
            if _safe_float(h.get("div_yield")) > 0.02:
                h["raw_weight"] *= 1.3
    elif goal_type == "growth":
        for h in holdings:
            if _safe_float(h.get("upside_pct")) > 0.15:
                h["raw_weight"] *= 1.2
    elif goal_type == "preservation":
        for h in holdings:
            if h.get("volatility", 0.3) < 0.20:
                h["raw_weight"] *= 1.3

    # ── Step 5: Correlation penalty for clustered positions ──────────
    if use_correlation:
        # Apply stressed correlation floor: min 0.6 for any pair
        stressed_corr = {}
        for (s1, s2), rho in corr_matrix.items():
            stressed_corr[(s1, s2)] = max(rho, 0.6) if s1 != s2 else 1.0

        # Identify correlated clusters (ρ > 0.7)
        # Penalize weight of positions in large correlated clusters
        cluster_sizes: dict[str, int] = defaultdict(int)
        for h in holdings:
            sym = h.get("symbol", "")
            count = 0
            for h2 in holdings:
                s2 = h2.get("symbol", "")
                if s2 != sym and stressed_corr.get((sym, s2), 0) > 0.7:
                    count += 1
            cluster_sizes[sym] = count

        for h in holdings:
            sym = h.get("symbol", "")
            cluster = cluster_sizes.get(sym, 0)
            if cluster >= 3:
                # In a cluster of 4+ correlated stocks → reduce weight by 30%
                h["raw_weight"] *= 0.7
                h["correlation_penalty"] = "large_cluster"
            elif cluster >= 1:
                # In a cluster of 2-3 → reduce by 15%
                h["raw_weight"] *= 0.85
                h["correlation_penalty"] = "small_cluster"
    else:
        stressed_corr = None

    # ── Step 6: Blend optimal with current (gradual rebalance) ────────
    # Don't fully optimize — move 60% toward optimal from current position.
    # This prevents "sell everything and rebuild" recommendations.
    REBALANCE_SPEED = 0.6  # 0 = keep current, 1 = full optimization
    total_raw = sum(h["raw_weight"] for h in holdings) or 1.0
    for h in holdings:
        optimal_weight = h["raw_weight"] / total_raw
        current_weight = h.get("weight", 0)
        # Blend: move 60% of the way from current toward optimal
        h["target_weight"] = current_weight + REBALANCE_SPEED * (optimal_weight - current_weight)
        h["optimal_weight"] = optimal_weight  # store for reference

    # Re-normalize after blending (weights may not sum to 1.0)
    blend_total = sum(h["target_weight"] for h in holdings) or 1.0
    for h in holdings:
        h["target_weight"] /= blend_total

    SOFT_POSITION_CAP = 0.12
    HARD_POSITION_CAP = 0.15
    MIN_POSITION = 0.005  # 0.5% min

    # Adaptive sector cap: scales with number of sectors held
    # If portfolio spans 3 sectors: 45% max per sector (need room)
    # If portfolio spans 8 sectors: 25% max per sector (well diversified)
    # If portfolio spans 11 sectors: 20% max per sector
    sector_counts: dict[str, int] = defaultdict(int)
    for h in holdings:
        sector_counts[h.get("sector") or "Unknown"] += 1
    num_sectors = max(1, len(sector_counts))

    # Formula: cap = max(0.20, min(0.50, 1.2 / num_sectors))
    # 3 sectors → 40%, 5 → 24%, 8 → 15% (but floor at 20%)
    adaptive_sector_cap = max(0.20, min(0.50, 1.2 / num_sectors))
    log.info("strategy sizing: %d sectors, adaptive sector cap=%.0f%%",
             num_sectors, adaptive_sector_cap * 100)

    for _iteration in range(5):
        changed = False

        # Hard position cap
        for h in holdings:
            if h["target_weight"] > HARD_POSITION_CAP + 0.001:
                h["target_weight"] = HARD_POSITION_CAP
                h["guardrail"] = "hard_cap"
                changed = True
            elif h["target_weight"] > SOFT_POSITION_CAP + 0.001:
                # Soft cap: only enforce if conviction < 70
                if h.get("conviction", 50) < 70:
                    h["target_weight"] = SOFT_POSITION_CAP
                    h["guardrail"] = "soft_cap"
                    changed = True

        # Min position: drop positions below 0.5% to 0
        for h in holdings:
            if 0 < h["target_weight"] < MIN_POSITION:
                h["target_weight"] = 0
                changed = True

        # Adaptive sector cap: scale with portfolio diversity
        sector_totals: dict[str, float] = defaultdict(float)
        for h in holdings:
            sector = h.get("sector") or "Unknown"
            sector_totals[sector] += h["target_weight"]

        for sector, total in sector_totals.items():
            if total > adaptive_sector_cap + 0.001:
                scale = adaptive_sector_cap / total
                for h in holdings:
                    if (h.get("sector") or "Unknown") == sector:
                        h["target_weight"] *= scale
                changed = True

        # Re-normalize
        current_total = sum(h["target_weight"] for h in holdings)
        if current_total > 0 and abs(current_total - 1.0) > 0.001:
            for h in holdings:
                h["target_weight"] /= current_total
            changed = True

        if not changed:
            break

    # ── Compute risk contribution for output ─────────────────────────
    if use_correlation:
        total_port_risk = 0.0
        weights = {h["symbol"]: h["target_weight"] for h in holdings}
        for h1 in holdings:
            for h2 in holdings:
                s1, s2 = h1["symbol"], h2["symbol"]
                w1, w2 = weights.get(s1, 0), weights.get(s2, 0)
                v1, v2 = vols.get(s1, 0.3), vols.get(s2, 0.3)
                rho = stressed_corr.get((s1, s2), 0.3) if stressed_corr else 0.3
                total_port_risk += w1 * w2 * v1 * v2 * rho

        import math
        port_vol = math.sqrt(max(total_port_risk, 1e-10))
        for h in holdings:
            sym = h["symbol"]
            w = h["target_weight"]
            v = vols.get(sym, 0.3)
            marginal = sum(
                weights.get(s2, 0) * vols.get(s2, 0.3) * (stressed_corr.get((sym, s2), 0.3) if stressed_corr else 0.3)
                for s2 in weights
            )
            h["risk_contribution"] = round(w * v * marginal / max(port_vol, 1e-10), 4)

        # Portfolio-level stats
        log.info("strategy sizing: %d holdings, port_vol=%.1f%%, correlation=%s, clusters=%d",
                 len(holdings), port_vol * 100, "real" if use_correlation else "fallback",
                 sum(1 for h in holdings if h.get("correlation_penalty")))

    return holdings


def _apply_cap(holdings: list[dict], key: str, cap: float) -> None:
    """Cap values and redistribute excess to uncapped positions."""
    excess = 0.0
    uncapped_total = 0.0
    for h in holdings:
        if h[key] > cap:
            excess += h[key] - cap
            h[key] = cap
        else:
            uncapped_total += h[key]

    if excess > 0 and uncapped_total > 0:
        for h in holdings:
            if h[key] < cap:
                h[key] += excess * (h[key] / uncapped_total)


def _normalize(holdings: list[dict], key: str) -> None:
    """Normalize values to sum to 1.0."""
    total = sum(h[key] for h in holdings) or 1.0
    for h in holdings:
        h[key] /= total


# ── Step 3: SOURCE (delegated to coverage_slots) ─────────────────────────────

# ── Step 4: CONSTRUCT TRADES ──────────────────────────────────────────────────

def _construct_trades(
    holdings: list[dict],
    opportunities: list[dict],
    total_value: float,
    user_id: str | None = None,
) -> list[dict]:
    """Convert target weight deltas into specific trades with dollar amounts."""
    trades: list[dict] = []

    for h in holdings:
        current = h.get("weight", 0.0)
        target = h.get("target_weight", current)
        delta = target - current

        if abs(delta) < MIN_TRADE_DELTA_PCT:
            continue

        dollar = abs(delta) * total_value

        if delta < 0:
            action = "TRIM"
            reason = _trim_reason(h, delta)
        else:
            action = "ADD MORE"
            reason = _add_reason(h, delta)

        trades.append({
            "symbol": h.get("symbol", ""),
            "action": action,
            "current_weight_pct": round(current * 100, 1),
            "target_weight_pct": round(target * 100, 1),
            "delta_pct": round(delta * 100, 1),
            "dollar_amount": round(dollar, 0),
            "sector": h.get("sector"),
            "conviction": h.get("conviction"),
            "reason": reason,
        })

    # Add best opportunities as BUY NEW — always show top picks regardless of trim capital
    for opp in opportunities[:5]:
        trades.append({
            "symbol": opp.get("symbol", ""),
            "action": "BUY NEW",
            "current_weight_pct": 0,
            "target_weight_pct": 0,
            "delta_pct": 0,
            "dollar_amount": 0,
            "sector": opp.get("sector"),
            "reason": opp.get("gap_reason", "portfolio_diversification"),
        })

    # Fallback: source from analyst_rankings if coverage_slots yielded nothing
    if not any(t["action"] == "BUY NEW" for t in trades) and user_id:
        try:
            eng = get_engine()
            with eng.connect() as conn:
                rows = conn.execute(text("""
                    SELECT ar.symbol, ar.analyst_view, MAX(ar.conviction) as conviction
                    FROM analyst_rankings ar
                    WHERE ar.analyst_view IN ('POSITIVE', 'VERY_POSITIVE')
                      AND ar.conviction >= 60
                      AND ar.symbol NOT IN (
                          SELECT symbol FROM portfolio_positions
                          WHERE user_id = :uid AND COALESCE(qty, 0) > 0
                      )
                    GROUP BY ar.symbol, ar.analyst_view
                    ORDER BY conviction DESC
                    LIMIT 5
                """), {"uid": user_id}).fetchall()
                for r in rows[:3]:
                    rd = dict(r._mapping)
                    trades.append({
                        "symbol": rd["symbol"],
                        "action": "BUY NEW",
                        "current_weight_pct": 0,
                        "target_weight_pct": 0,
                        "delta_pct": 0,
                        "dollar_amount": 0,
                        "sector": "",
                        "reason": f"Analyst rated {rd.get('analyst_view', 'POSITIVE')} with {rd.get('conviction', 0)}% conviction",
                    })
        except Exception as exc:
            log.warning("analyst_rankings opportunity fallback failed: %s", exc)

    # Ultimate fallback: top sell-side rated stocks not already held
    if not any(t["action"] == "BUY NEW" for t in trades) and user_id:
        try:
            eng = get_engine()
            with eng.connect() as conn:
                rows = conn.execute(text("""
                    SELECT DISTINCT sr.symbol, sr.consensus_rating
                    FROM sell_side_ratings sr
                    WHERE sr.consensus_rating >= 4.0
                      AND sr.symbol NOT IN (
                          SELECT symbol FROM portfolio_positions
                          WHERE user_id = :uid AND COALESCE(qty, 0) > 0
                      )
                    ORDER BY sr.consensus_rating DESC
                    LIMIT 3
                """), {"uid": user_id}).fetchall()
                for r in rows:
                    rd = dict(r._mapping)
                    trades.append({
                        "symbol": rd["symbol"],
                        "action": "BUY NEW",
                        "current_weight_pct": 0,
                        "target_weight_pct": 0,
                        "delta_pct": 0,
                        "dollar_amount": 0,
                        "sector": "",
                        "reason": f"Strong sell-side consensus ({rd.get('consensus_rating', 0):.1f}/5)",
                    })
        except Exception as exc:
            log.warning("sell_side_ratings opportunity fallback failed: %s", exc)

    # Sort: BUY NEW first, then by absolute delta (biggest moves first)
    trades.sort(key=lambda t: (0 if t.get("action") == "BUY NEW" else 1, -abs(t.get("delta_pct", 0))))
    return trades


def _trim_reason(h: dict, delta: float) -> str:
    weight = h.get("weight", 0)
    if weight > 0.15:
        return f"Over-concentrated at {weight:.0%} — reduce to target {h.get('target_weight', 0):.0%}"
    if h.get("conviction", 50) < 40:
        return f"Low conviction ({h.get('conviction', 0):.0f}/100) — reduce exposure"
    return f"Rebalance from {weight:.0%} to {h.get('target_weight', 0):.0%}"


def _add_reason(h: dict, delta: float) -> str:
    if h.get("conviction", 50) > 70:
        return f"High conviction ({h.get('conviction', 0):.0f}/100) — increase to target"
    return f"Underweight at {h.get('weight', 0):.0%} — increase to {h.get('target_weight', 0):.0%}"


# ── Step 5: IMPACT + REGIME ───────────────────────────────────────────────────

def _project_impact(diagnosis: dict, trades: list[dict]) -> dict:
    """Estimate portfolio improvement from proposed trades."""
    _conc_pi = diagnosis.get("concentration", {})
    _lt_pi = _conc_pi.get("look_through") or {}
    current_hhi = _lt_pi.get("effective_hhi") or _conc_pi.get("hhi", 0)
    sector_gaps = diagnosis.get("sector_gaps", [])

    # Estimate new HHI after trades
    trim_total = sum(t["dollar_amount"] for t in trades if t["action"] == "TRIM")
    buy_count = len([t for t in trades if t["action"] == "BUY NEW"])
    gaps_filled = [t["sector"] for t in trades if t["action"] == "BUY NEW" and t.get("sector")]

    # Rough HHI improvement: trimming the largest position reduces HHI significantly
    estimated_hhi_reduction = 0
    for t in trades:
        if t["action"] == "TRIM" and t["current_weight_pct"] > 15:
            # HHI reduction ≈ (old_weight² - new_weight²) × 10000
            old_w = t["current_weight_pct"] / 100
            new_w = t["target_weight_pct"] / 100
            estimated_hhi_reduction += int((old_w ** 2 - new_w ** 2) * 10000)

    sectors_current = 11 - len(sector_gaps)
    sectors_after = sectors_current + len(set(gaps_filled))

    return {
        "current_hhi": current_hhi,
        "estimated_hhi_after": max(0, current_hhi - estimated_hhi_reduction),
        "hhi_improvement": estimated_hhi_reduction,
        "capital_freed": round(trim_total, 0),
        "new_positions": buy_count,
        "gaps_filled": gaps_filled,
        "gaps_remaining": [g for g in sector_gaps if g not in gaps_filled],
        "trade_count": len(trades),
        "sectors_current": sectors_current,
        "sectors_after": min(11, sectors_after),
    }


def _assess_regime_vulnerability(tilts: dict) -> list[dict]:
    """Assess portfolio exposure to macro regime shifts using factor tilts."""
    vulnerabilities: list[dict] = []

    beta_data = tilts.get("beta", {})
    beta = _safe_float(beta_data.get("portfolio") if isinstance(beta_data, dict) else beta_data)
    if not beta:
        beta = 1.0

    momentum_data = tilts.get("momentum", {})
    mom_tilt = _safe_float(momentum_data.get("tilt") if isinstance(momentum_data, dict) else 0)

    value_data = tilts.get("value", {})
    val_tilt = _safe_float(value_data.get("tilt") if isinstance(value_data, dict) else 0)

    quality_data = tilts.get("quality", {})
    qual_tilt = _safe_float(quality_data.get("tilt") if isinstance(quality_data, dict) else 0)

    if beta > 1.3:
        vulnerabilities.append({
            "regime": "recession",
            "exposure": "high",
            "reason": f"Portfolio beta {beta:.1f}x means {(beta - 1) * 100:.0f}% more downside than market in selloffs",
            "hedge": "Add low-beta defensive stocks (utilities, consumer staples) or increase cash",
        })

    if mom_tilt > 0.2 and val_tilt < -0.1:
        vulnerabilities.append({
            "regime": "rate_spike",
            "exposure": "high",
            "reason": "Heavy growth/momentum tilt with no value ballast — rate increases compress growth multiples",
            "hedge": "Add value stocks with strong free cash flow (energy, financials, industrials)",
        })

    if qual_tilt < -0.2:
        vulnerabilities.append({
            "regime": "credit_stress",
            "exposure": "moderate",
            "reason": "Below-average quality tilt — weak balance sheets suffer in credit tightening",
            "hedge": "Rotate toward high-quality companies with low debt and strong cash generation",
        })

    if not vulnerabilities:
        vulnerabilities.append({
            "regime": "balanced",
            "exposure": "low",
            "reason": "Factor exposures are reasonably balanced — no extreme regime vulnerability detected",
        })

    return vulnerabilities


# ── Step 3: QUALITY — Swap Recommendations ───────────────────────────────────

def _get_sector_alternatives(
    sector: str,
    exclude_symbols: set[str],
    region: str = "us",
    limit: int = 5,
) -> list[dict]:
    """Get POSITIVE-rated symbols in a sector from analyst_rankings + screen_results."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT ON (ar.symbol)
                    ar.symbol, ar.analyst_view, ar.conviction, ar.upside_pct,
                    sr.sector, sr.industry, sr.market_cap, sr.vol_1y,
                    ar.probability_bull, ar.primary_risk
                FROM analyst_rankings ar
                JOIN screen_results sr ON sr.symbol = ar.symbol
                WHERE ar.analyst_view = 'POSITIVE'
                  AND sr.sector = :sector
                  AND sr.region = :region
                  AND sr.market_cap > 5000000000
                ORDER BY ar.symbol, ar.run_ts DESC
            """), {"sector": sector, "region": region}).fetchall()
            return [
                {
                    "symbol": r[0], "view": r[1], "conviction": r[2] or 50,
                    "upside_pct": r[3], "sector": r[4], "industry": r[5],
                    "market_cap": r[6], "vol_1y": r[7],
                    "probability_bull": r[8], "primary_risk": r[9],
                }
                for r in rows
                if r[0] not in exclude_symbols
            ][:limit]
    except Exception as e:
        log.warning("_get_sector_alternatives(%s) failed: %s", sector, e)
        return []


def _score_quality_swaps(
    holdings: list[dict],
    max_swaps: int = MAX_SWAPS,
    min_delta: float = MIN_SWAP_COMPOSITE_DELTA,
) -> list[dict]:
    """
    Step 3: For each weak holding, find a better alternative in the same sector.
    Deterministic scoring — no LLM.
    """
    held_symbols = {h["symbol"] for h in holdings}
    swaps: list[dict] = []

    for h in holdings:
        view = h.get("analyst_view", "NEUTRAL")
        conv = h.get("conviction", 50)

        # Only consider swaps for non-POSITIVE holdings
        if view == "POSITIVE" and conv >= 55:
            continue

        sector = h.get("sector")
        if not sector:
            continue

        candidates = _get_sector_alternatives(sector, held_symbols)
        if not candidates:
            continue

        h_upside = _safe_float(h.get("upside_pct"))
        h_mktcap = _safe_float(h.get("market_cap"))

        best_candidate = None
        best_score = 0.0

        for c in candidates:
            c_conv = _safe_float(c.get("conviction"))
            c_upside = _safe_float(c.get("upside_pct"))
            c_mktcap = _safe_float(c.get("market_cap"))

            # Composite delta scoring
            conviction_delta = max(0, c_conv - conv)  # 0-50 range
            upside_delta = max(0, (c_upside - h_upside) * 100)  # 0-50 range

            # Forensic clean — modulated by debate probability_bull when available
            forensic_score = 15.0
            c_prob = _safe_float(c.get("probability_bull"))
            if STRATEGY_DEBATE_SCORING and c_prob and c_prob > 0:
                # 0.5 = neutral (15pts), 0.8 = +9pts, 0.3 = -6pts
                forensic_score = max(0.0, min(30.0, 15.0 + (c_prob - 0.5) * 30.0))

            # Liquidity match: penalize if candidate is much smaller
            liquidity_score = 15.0
            if h_mktcap > 0 and c_mktcap > 0 and c_mktcap < 0.3 * h_mktcap:
                liquidity_score = 0.0

            composite = (
                0.40 * conviction_delta +
                0.30 * upside_delta +
                0.15 * forensic_score +
                0.15 * liquidity_score
            )

            if composite > best_score:
                best_score = composite
                best_candidate = c

        if best_candidate and best_score >= min_delta:
            swaps.append({
                "sell_symbol": h["symbol"],
                "sell_view": view,
                "sell_conviction": conv,
                "sell_upside_pct": h_upside,
                "sell_primary_risk": h.get("primary_risk"),
                "buy_symbol": best_candidate["symbol"],
                "buy_view": best_candidate["view"],
                "buy_conviction": best_candidate["conviction"],
                "buy_upside_pct": _safe_float(best_candidate.get("upside_pct")),
                "buy_probability_bull": best_candidate.get("probability_bull"),
                "buy_primary_risk": best_candidate.get("primary_risk"),
                "sector": sector,
                "industry": best_candidate.get("industry"),
                "composite_delta": round(best_score, 1),
                "dollar_amount": round(h.get("mkt_value", 0), 0),
            })

    # Sort by composite delta (best swaps first), limit
    swaps.sort(key=lambda s: s["composite_delta"], reverse=True)
    return swaps[:max_swaps]


# ── Step 4: ALIGN — Goal Profile Matching ────────────────────────────────────

GOAL_PROFILES: dict[str, dict] = {
    "income": {
        "min_div_yield": 0.02,
        "max_beta": 0.9,
        "preferred_sectors": {"Utilities", "Real Estate", "Consumer Defensive", "Financial Services"},
        "min_piotroski_avg": 5,
    },
    "growth": {
        "min_conviction_avg": 55,
        "min_upside_avg": 0.10,
        "preferred_sectors": {"Technology", "Healthcare", "Communication Services"},
    },
    "preservation": {
        "max_vol": 0.15,
        "max_beta": 0.7,
        "max_hhi": 1200,
        "min_piotroski_avg": 6,
        "preferred_sectors": {"Utilities", "Consumer Defensive", "Healthcare"},
    },
    "retirement": {
        "min_div_yield": 0.015,
        "max_beta": 1.0,
        "min_conviction_avg": 50,
    },
}


def _compute_portfolio_metrics(holdings: list[dict]) -> dict:
    """Compute portfolio-level weighted averages for goal alignment."""
    total_value = sum(h.get("mkt_value", 0) for h in holdings) or 1.0
    avg_conviction = 0.0
    avg_beta = 0.0
    avg_vol = 0.0
    avg_div_yield = 0.0

    for h in holdings:
        w = h.get("mkt_value", 0) / total_value
        avg_conviction += w * _safe_float(h.get("conviction", 50))
        avg_beta += w * _safe_float(h.get("beta", 1.0))
        avg_vol += w * _safe_float(h.get("volatility", 0.3))
        avg_div_yield += w * _safe_float(h.get("div_yield", 0))

    # Sector exposure in preferred sectors
    sector_weights: dict[str, float] = defaultdict(float)
    for h in holdings:
        s = h.get("sector") or "Unknown"
        sector_weights[s] += h.get("mkt_value", 0) / total_value

    return {
        "avg_conviction": round(avg_conviction, 1),
        "avg_beta": round(avg_beta, 2),
        "avg_vol": round(avg_vol, 3),
        "avg_div_yield": round(avg_div_yield, 4),
        "sector_weights": dict(sector_weights),
    }


def _check_goal_alignment(
    holdings: list[dict],
    goals: list[dict],
    diagnosis: dict,
) -> list[dict]:
    """Step 4: Check portfolio metrics against goal profile requirements."""
    if not goals:
        return []

    metrics = _compute_portfolio_metrics(holdings)
    results: list[dict] = []

    for goal in goals:
        goal_type = (goal.get("goal_type") or goal.get("type") or "custom").lower()
        profile = GOAL_PROFILES.get(goal_type, {})
        if not profile:
            continue

        gaps: list[dict] = []
        alignment_score = 100

        # Check each metric in the profile
        if "min_div_yield" in profile and metrics["avg_div_yield"] < profile["min_div_yield"]:
            gap = profile["min_div_yield"] - metrics["avg_div_yield"]
            gaps.append({
                "metric": "dividend_yield",
                "current": metrics["avg_div_yield"],
                "target": profile["min_div_yield"],
                "fix": "Add dividend-paying stocks in Utilities, REITs, or Consumer Staples",
            })
            alignment_score -= min(30, int(gap / profile["min_div_yield"] * 100))

        if "max_beta" in profile and metrics["avg_beta"] > profile["max_beta"]:
            gaps.append({
                "metric": "beta",
                "current": metrics["avg_beta"],
                "target": profile["max_beta"],
                "fix": "Reduce high-beta positions, add defensive stocks",
            })
            alignment_score -= 15

        if "min_conviction_avg" in profile and metrics["avg_conviction"] < profile["min_conviction_avg"]:
            gaps.append({
                "metric": "avg_conviction",
                "current": metrics["avg_conviction"],
                "target": profile["min_conviction_avg"],
                "fix": "Swap low-conviction holdings for higher-rated alternatives",
            })
            alignment_score -= 15

        if "min_upside_avg" in profile:
            # Compute avg upside from holdings
            avg_up = 0.0
            count = 0
            for h in holdings:
                up = h.get("upside_pct")
                if up is not None:
                    avg_up += up
                    count += 1
            avg_up = avg_up / count if count else 0
            if avg_up < profile["min_upside_avg"]:
                gaps.append({
                    "metric": "avg_upside",
                    "current": round(avg_up, 3),
                    "target": profile["min_upside_avg"],
                    "fix": "Replace low-upside holdings with higher-conviction growth stocks",
                })
                alignment_score -= 15

        if "max_vol" in profile and metrics["avg_vol"] > profile["max_vol"]:
            gaps.append({
                "metric": "portfolio_volatility",
                "current": metrics["avg_vol"],
                "target": profile["max_vol"],
                "fix": "Reduce volatile positions, add low-vol defensive stocks",
            })
            alignment_score -= 15

        if "max_hhi" in profile:
            _conc_ga = diagnosis.get("concentration", {})
            _lt_ga = _conc_ga.get("look_through") or {}
            current_hhi = _lt_ga.get("effective_hhi") or _conc_ga.get("hhi", 0)
            if current_hhi > profile["max_hhi"]:
                gaps.append({
                    "metric": "concentration_hhi",
                    "current": current_hhi,
                    "target": profile["max_hhi"],
                    "fix": "Spread positions more evenly — trim concentrated positions",
                })
                alignment_score -= 20

        results.append({
            "goal": goal.get("name") or goal.get("goal_type") or goal_type,
            "goal_type": goal_type,
            "alignment_score": max(0, alignment_score),
            "gaps": gaps,
            "metrics": metrics,
        })

    return results


# ── Step 5: SYNTHESIZE — Agentic LLM Validation ─────────────────────────────

def _build_synth_prompt(
    diagnosis: dict,
    swaps: list[dict],
    rebalances: list[dict],
    goal_gaps: list[dict],
    total_value: float,
) -> str:
    """Assemble context for the synthesis LLM."""
    _conc_sp = diagnosis.get("concentration", {})
    _lt_sp = _conc_sp.get("look_through") or {}
    _sp_hhi = _lt_sp.get("effective_hhi") or _conc_sp.get("hhi", "N/A")
    lines = [
        f"PORTFOLIO: ${total_value:,.0f}, {diagnosis.get('position_count', 0)} positions, "
        f"HHI {_sp_hhi}",
    ]

    # Sector gaps
    gaps = diagnosis.get("sector_gaps", [])
    if gaps:
        lines.append(f"MISSING SECTORS: {', '.join(gaps[:5])}")

    # Goals
    for ga in goal_gaps:
        if ga.get("gaps"):
            gap_strs = [f"{g['metric']}: {g['current']}→{g['target']}" for g in ga["gaps"][:3]]
            lines.append(f"GOAL '{ga['goal']}' GAPS: {'; '.join(gap_strs)}")

    # Proposed swaps
    if swaps:
        lines.append("\nPROPOSED SWAPS:")
        for s in swaps:
            risk_note = ""
            if s.get("buy_primary_risk"):
                risk_note = f" [RISK: {s['buy_primary_risk']}]"
            prob_note = ""
            if s.get("buy_probability_bull") is not None:
                prob_note = f" prob_bull={s['buy_probability_bull']:.0%}"
            lines.append(
                f"  SELL {s['sell_symbol']} ({s['sell_view']}, conv={s['sell_conviction']}, "
                f"up={s['sell_upside_pct']:+.0%}) → "
                f"BUY {s['buy_symbol']} ({s['buy_view']}, conv={s['buy_conviction']}, "
                f"up={s['buy_upside_pct']:+.0%}{prob_note}) in {s['sector']} [${s['dollar_amount']:,.0f}]{risk_note}"
            )

    # Proposed rebalances (top 5)
    rebal = [r for r in rebalances if abs(r.get("delta_pct", 0)) >= 2][:5]
    if rebal:
        lines.append("\nPROPOSED REBALANCES:")
        for r in rebal:
            lines.append(
                f"  {r['action']} {r['symbol']}: {r['current_weight_pct']}%→{r['target_weight_pct']}% "
                f"[${r['dollar_amount']:,.0f}]"
            )

    return "\n".join(lines)


def _parse_synth_response(raw: str) -> dict:
    """Parse LLM JSON with fallback."""
    import json
    try:
        # Try to extract JSON from response
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text)
    except Exception:
        return {}


def _fallback_synthesis(swaps: list[dict], rebalances: list[dict]) -> dict:
    """Deterministic fallback if LLM fails."""
    validated = [
        {
            "sell": s["sell_symbol"],
            "buy": s["buy_symbol"],
            "approved": True,
            "reasoning": f"Quality upgrade: {s['buy_symbol']} (conv={s['buy_conviction']}) replaces "
                        f"{s['sell_symbol']} (conv={s['sell_conviction']}) in {s['sector']}",
            "priority": i + 1,
        }
        for i, s in enumerate(swaps) if s.get("composite_delta", 0) >= 30
    ]

    sequence = []
    # Trims first (frees capital)
    for r in rebalances:
        if r["action"] == "TRIM":
            sequence.append(f"TRIM {r['symbol']} to {r['target_weight_pct']}%")
    # Then swaps
    for v in validated:
        sequence.append(f"SWAP {v['sell']} → {v['buy']}")
    # Then adds
    for r in rebalances:
        if r["action"] in ("ADD MORE", "BUY NEW"):
            sequence.append(f"{r['action']} {r['symbol']} to {r['target_weight_pct']}%")

    return {
        "validated_swaps": validated,
        "trade_sequence": sequence[:8],
        "goal_actions": [],
        "cautions": [],
    }


def _synthesize_strategy(
    diagnosis: dict,
    swaps: list[dict],
    rebalances: list[dict],
    goal_gaps: list[dict],
    total_value: float,
) -> dict:
    """
    Step 5: Agentic synthesis — LLM validates swaps and sequences trades.
    Uses Haiku for speed (~1-2s, ~$0.001).
    Falls back to deterministic if LLM fails.
    """
    if not STRATEGY_SYNTH_ENABLED:
        return _fallback_synthesis(swaps, rebalances)

    context = _build_synth_prompt(diagnosis, swaps, rebalances, goal_gaps, total_value)

    system = (
        "You are a portfolio strategist. Given a portfolio summary, proposed swaps, "
        "and rebalances, validate and sequence the actions.\n\n"
        "Rules:\n"
        "- Approve or reject each swap with a one-sentence reasoning\n"
        "- Reject swaps where replacement has materially different risk profile\n"
        "- Sequence trades: highest-impact, lowest-risk first\n"
        "- Suggest goal-specific actions using freed capital\n"
        "- Never recommend more than 8 total actions\n"
        "- Return JSON only: {validated_swaps: [{sell, buy, approved, reasoning, priority}], "
        "trade_sequence: [strings], goal_actions: [{goal, action}], cautions: [strings]}"
    )

    try:
        import anthropic
        client = anthropic.Anthropic(timeout=15)
        resp = client.messages.create(
            model=STRATEGY_SYNTH_MODEL,
            max_tokens=600,
            system=system,
            messages=[{"role": "user", "content": context}],
        )
        # See anthropic_text: content[0] may be a ThinkingBlock on 5-series models.
        from ..integrations.anthropic_text import extract_text
        raw = extract_text(resp) or ""
        parsed = _parse_synth_response(raw)
        if parsed.get("validated_swaps") or parsed.get("trade_sequence"):
            log.info("strategy synthesis: LLM approved %d swaps, %d sequence steps",
                     len(parsed.get("validated_swaps", [])), len(parsed.get("trade_sequence", [])))
            return parsed
    except Exception as e:
        log.warning("strategy synthesis LLM failed, using fallback: %s", e)

    return _fallback_synthesis(swaps, rebalances)


# ── MAIN ENTRY POINT ──────────────────────────────────────────────────────────

def generate_portfolio_strategy(user_id: str, region: str = "us") -> dict:
    """
    The core product output. Professional-grade portfolio strategy.
    Same pipeline for every user; parameters (goals, risk tolerance, cap) differ.

    Returns:
        {
            "ok": True,
            "diagnosis": {...},
            "target_weights": [{symbol, current_weight, target_weight, conviction, ...}],
            "trades": [{symbol, action, dollar_amount, delta_pct, reason, ...}],
            "impact": {current_hhi, estimated_hhi_after, capital_freed, gaps_filled, ...},
            "regime": [{regime, exposure, reason, hedge}],
            "coverage": {used, cap},
        }
    """
    try:
        # ── Step 1: DIAGNOSE ─────────────────────────────────────────
        diagnosis = _diagnose(user_id, region=region)
        total_value = diagnosis.get("portfolio_value", 0)

        if not total_value or diagnosis.get("position_count", 0) == 0:
            return {"ok": True, "diagnosis": diagnosis, "target_weights": [], "trades": [],
                    "swaps": [], "goal_alignment": [], "trade_sequence": [],
                    "impact": {}, "regime": diagnosis.get("regime_vulnerability", []),
                    "coverage": {}, "reason": "no_portfolio"}

        # ── Step 2: SIZE (target weights) ────────────────────────────
        from .coverage_slots import get_user_holdings_by_weight
        holdings = get_user_holdings_by_weight(user_id, region=region)

        # Batch enrich with sector + analyst view (2 queries instead of 98)
        try:
            syms = [h["symbol"] for h in holdings]
            eng = get_engine()
            with eng.connect() as conn:
                # Batch: screen_results
                sr_rows = conn.execute(text(
                    "SELECT DISTINCT ON (symbol) symbol, sector, industry, market_cap, div_yield, vol_1y "
                    "FROM screen_results WHERE symbol = ANY(:syms) ORDER BY symbol, run_ts DESC"
                ), {"syms": syms}).fetchall()
                sr_map = {r[0]: r for r in sr_rows}

                # Batch: analyst_rankings
                ar_rows = conn.execute(text(
                    "SELECT DISTINCT ON (symbol) symbol, analyst_view, conviction, upside_pct "
                    "FROM analyst_rankings WHERE symbol = ANY(:syms) ORDER BY symbol, run_ts DESC"
                ), {"syms": syms}).fetchall()
                ar_map = {r[0]: r for r in ar_rows}

            for h in holdings:
                sym = h["symbol"]
                sr = sr_map.get(sym)
                if sr:
                    h["sector"] = sr[1]
                    h["industry"] = sr[2]
                    h["market_cap"] = sr[3]
                    h["div_yield"] = sr[4]
                    h["volatility"] = float(sr[5]) if sr[5] else 0.30
                ar = ar_map.get(sym)
                if ar:
                    h["analyst_view"] = ar[1]
                    # Phase 7.52 — drop the silent `or 50` fallback that
                    # made under-covered symbols indistinguishable from
                    # real Lead Analyst verdicts. When the source row
                    # has no conviction, we now leave it as None and
                    # tag `conviction_basis = "missing"` so the frontend
                    # can hide the badge instead of displaying a fake 50.
                    raw_conv = ar[2]
                    if raw_conv is not None:
                        h["conviction"] = raw_conv
                        h["conviction_basis"] = "analyst"
                    else:
                        h["conviction"] = None
                        h["conviction_basis"] = "missing"
                    h["upside_pct"] = ar[3]
                else:
                    # No analyst_rankings row at all — symbol hasn't been
                    # touched by the Lead Analyst yet (under-covered).
                    h["conviction"] = None
                    h["conviction_basis"] = "missing"
        except Exception as e:
            log.warning("strategy: batch enrich failed: %s", e)

        target_weights = _compute_target_weights(
            holdings=holdings,
            risk=diagnosis.get("_risk", {}),
            goals=diagnosis.get("goals", []),
        )

        # Update quality pillar score with actual conviction data
        avg_conv = sum(h.get("conviction", 50) for h in holdings) / max(len(holdings), 1)
        positive_pct = sum(1 for h in holdings if h.get("analyst_view") == "POSITIVE") / max(len(holdings), 1)
        diagnosis["pillar_scores"]["quality"] = max(0, min(100, int(avg_conv * 0.7 + positive_pct * 100 * 0.3)))

        # ── Step 3: QUALITY (swap recommendations) ───────────────────
        swaps: list[dict] = []
        if STRATEGY_QUALITY_ENABLED:
            try:
                swaps = _score_quality_swaps(holdings)
                log.info("strategy: %d swap candidates found", len(swaps))
            except Exception as e:
                log.warning("strategy quality step failed: %s", e)

        # ── Step 4: ALIGN (goal profile matching) ────────────────────
        goal_alignment: list[dict] = []
        if STRATEGY_GOALS_ENABLED:
            try:
                goal_alignment = _check_goal_alignment(
                    holdings, diagnosis.get("goals", []), diagnosis
                )
            except Exception as e:
                log.warning("strategy goal alignment failed: %s", e)

        # Finalize pillar scores
        if goal_alignment:
            diagnosis["pillar_scores"]["goal_alignment"] = round(
                sum(ga["alignment_score"] for ga in goal_alignment) / len(goal_alignment)
            )
        else:
            diagnosis["pillar_scores"]["goal_alignment"] = 50  # no goals set = neutral

        ps = diagnosis["pillar_scores"]
        ps["composite"] = round(
            ps["concentration"] * 0.25 + ps["quality"] * 0.25 +
            ps["risk"] * 0.20 + ps["diversification"] * 0.15 +
            ps["goal_alignment"] * 0.15
        )

        # ── Step 5: SYNTHESIZE (agentic LLM validation) ─────────────
        # Build preliminary rebalances for the LLM to sequence
        prelim_trades = _construct_trades(
            holdings=target_weights,
            opportunities=[],
            total_value=total_value,
        )

        synthesis: dict = {}
        if (swaps or goal_alignment) and STRATEGY_SYNTH_ENABLED:
            try:
                synthesis = _synthesize_strategy(
                    diagnosis, swaps, prelim_trades, goal_alignment, total_value
                )
            except Exception as e:
                log.warning("strategy synthesis failed: %s", e)
                synthesis = _fallback_synthesis(swaps, prelim_trades)
        elif swaps:
            synthesis = _fallback_synthesis(swaps, prelim_trades)

        # ── Step 6: CONSTRUCT (trades with SWAPs) ────────────────────
        from .coverage_slots import compute_user_coverage
        coverage = compute_user_coverage(user_id, region=region)

        # Add validated swaps to trades
        validated_swaps = synthesis.get("validated_swaps", [])
        trades = _construct_trades(
            holdings=target_weights,
            opportunities=coverage.get("opportunities", []),
            total_value=total_value,
            user_id=user_id,
        )

        # Insert SWAP trades for approved swaps
        for vs in validated_swaps:
            if not vs.get("approved", True):
                continue
            # Find the original swap data
            orig = next((s for s in swaps if s["sell_symbol"] == vs.get("sell")), None)
            if orig:
                trades.append({
                    "symbol": orig["sell_symbol"],
                    "action": "SWAP",
                    "swap_to": orig["buy_symbol"],
                    "current_weight_pct": round(orig["dollar_amount"] / total_value * 100, 1) if total_value else 0,
                    "target_weight_pct": round(orig["dollar_amount"] / total_value * 100, 1) if total_value else 0,
                    "delta_pct": 0,
                    "dollar_amount": orig["dollar_amount"],
                    "sector": orig["sector"],
                    "conviction_before": orig["sell_conviction"],
                    "conviction_after": orig["buy_conviction"],
                    "reason": vs.get("reasoning", f"Quality upgrade in {orig['sector']}"),
                    "priority": vs.get("priority", 99),
                })

        # Sort: swaps first, then BUY NEW, then rebalances by delta
        trades.sort(key=lambda t: (
            0 if t["action"] == "SWAP" else (1 if t["action"] == "BUY NEW" else 2),
            t.get("priority", 99) if t["action"] == "SWAP" else 99,
            -abs(t.get("delta_pct", 0)),
        ))
        # Keep BUY NEW opportunities even if over MAX_TRADES
        buy_new = [t for t in trades if t["action"] == "BUY NEW"]
        others = [t for t in trades if t["action"] != "BUY NEW"][:MAX_TRADES]
        trades = others + buy_new

        # ── Step 7: IMPACT + MONITOR ─────────────────────────────────
        impact = _project_impact(diagnosis, trades)

        # Add quality + goal metrics to impact
        if swaps:
            impact["swap_count"] = len(validated_swaps)
            impact["avg_conviction_uplift"] = round(
                sum(s["buy_conviction"] - s["sell_conviction"] for s in swaps) / len(swaps), 1
            )
        if goal_alignment:
            impact["goal_alignment_scores"] = {
                ga["goal"]: ga["alignment_score"] for ga in goal_alignment
            }

        # Clean up internal fields
        diagnosis.pop("_xray", None)
        diagnosis.pop("_risk", None)

        return {
            "ok": True,
            "diagnosis": diagnosis,
            "target_weights": [
                {
                    "symbol": h["symbol"],
                    "current_weight_pct": round(h.get("weight", 0) * 100, 1),
                    "target_weight_pct": round(h.get("target_weight", 0) * 100, 1),
                    "delta_pct": round((h.get("target_weight", 0) - h.get("weight", 0)) * 100, 1),
                    "conviction": h.get("conviction"),
                    "volatility": round(h.get("volatility", 0.3), 3),
                    "sector": h.get("sector"),
                    "analyst_view": h.get("analyst_view"),
                    "upside_pct": h.get("upside_pct"),
                }
                for h in target_weights
            ],
            "swaps": swaps,
            "goal_alignment": goal_alignment,
            "trades": trades,
            "trade_sequence": synthesis.get("trade_sequence", []),
            "impact": impact,
            "regime": diagnosis.get("regime_vulnerability", []),
            "coverage": {
                "used": coverage.get("used", 0),
                "cap": coverage.get("cap", 0),
            },
            "cautions": synthesis.get("cautions", []),
            "disclaimer": "For informational purposes only. This is data-driven analysis, not investment advice. "
                          "Consult a qualified financial advisor before making investment decisions. "
                          "Past performance does not guarantee future results. Investing involves risk, including possible loss of principal.",
        }
    except Exception as e:
        log.exception("generate_portfolio_strategy failed: %s", e)
        return {"ok": False, "error": str(e)}
