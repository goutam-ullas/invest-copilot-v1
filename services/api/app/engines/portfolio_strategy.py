"""Portfolio Strategy Engine — Professional-grade portfolio construction.

Orchestrates 9 existing engines into a unified 5-step pipeline:
  1. DIAGNOSE  → risk profile, factor exposures, concentration, gaps
  2. SIZE      → target weights (conviction × 1/vol × 1/corr, capped)
  3. SOURCE    → gap-filling opportunities (from coverage_slots)
  4. CONSTRUCT → specific trades with dollar amounts
  5. MONITOR   → drift alerts, regime vulnerability

Same pipeline for every user. Parameters (goals, risk tolerance, cap) differ.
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

    try:
        from .portfolio_xray import compute_portfolio_xray
        xray_result = compute_portfolio_xray(user_id, region=region)
    except Exception as e:
        log.warning("strategy diagnose: xray failed: %s", e)

    try:
        from .risk_analytics import compute_portfolio_risk
        risk_result = compute_portfolio_risk(user_id, region=region)
    except Exception as e:
        log.warning("strategy diagnose: risk failed: %s", e)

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
        total_value = sum(h.get("mkt_value", 0) for h in _holdings)
    except Exception:
        pass

    return {
        "portfolio_value": total_value,
        "position_count": concentration.get("position_count", 0),
        "concentration": concentration,
        "sector_weights": xray.get("sector_weights", []),
        "sector_gaps": xray.get("missing_sectors", []),
        "factor_tilts": tilts,
        "risk_profile": {
            "var_95": risk_result.get("portfolio_var_95"),
            "cvar_95": risk_result.get("portfolio_cvar_95"),
            "diversification_ratio": risk_result.get("diversification_ratio"),
        },
        "risk_flags": xray.get("risk_flags", []),
        "goals": goals,
        "regime_vulnerability": _assess_regime_vulnerability(tilts),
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
    Professional position sizing: conviction × (1/vol) × sector balance.
    Returns holdings with 'target_weight' added.
    """
    if not holdings:
        return []

    # Compute raw weights
    for h in holdings:
        sym = h.get("symbol", "")
        conviction = _get_conviction(sym)
        vol = _get_volatility(sym)

        # Risk parity-lite: conviction / volatility
        # Higher conviction + lower vol → more weight
        raw = (conviction / 100.0) * (1.0 / max(vol, 0.10))
        h["conviction"] = conviction
        h["volatility"] = vol
        h["raw_weight"] = raw

    # Normalize to sum to 1.0
    total_raw = sum(h["raw_weight"] for h in holdings) or 1.0
    for h in holdings:
        h["target_weight"] = h["raw_weight"] / total_raw

    # Iterative cap enforcement (position + sector)
    # Run multiple passes since capping one redistributes to others
    for _iteration in range(5):
        changed = False

        # Position cap: no single position > max_position_pct
        for h in holdings:
            if h["target_weight"] > max_position_pct + 0.001:
                h["target_weight"] = max_position_pct
                changed = True

        # Sector cap: no sector total > max_sector_pct
        sector_totals: dict[str, float] = defaultdict(float)
        for h in holdings:
            sector = h.get("sector") or "Unknown"
            sector_totals[sector] += h["target_weight"]

        for sector, total in sector_totals.items():
            if total > max_sector_pct + 0.001:
                scale = max_sector_pct / total
                for h in holdings:
                    if (h.get("sector") or "Unknown") == sector:
                        h["target_weight"] *= scale
                changed = True

        # Re-normalize (don't inflate capped positions — just scale uncapped)
        current_total = sum(h["target_weight"] for h in holdings)
        if current_total > 0 and abs(current_total - 1.0) > 0.001:
            # Scale all proportionally — caps may slightly exceed after this
            for h in holdings:
                h["target_weight"] /= current_total
            changed = True

        if not changed:
            break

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

    # Add new positions from opportunities using freed capital
    freed = sum(t["dollar_amount"] for t in trades if t["action"] == "TRIM")
    for opp in opportunities[:5]:
        if freed <= 0:
            break
        alloc = min(freed, total_value * MAX_NEW_POSITION_PCT)
        trades.append({
            "symbol": opp.get("symbol", ""),
            "action": "BUY NEW",
            "current_weight_pct": 0,
            "target_weight_pct": round((alloc / total_value) * 100, 1) if total_value else 0,
            "delta_pct": round((alloc / total_value) * 100, 1) if total_value else 0,
            "dollar_amount": round(alloc, 0),
            "sector": opp.get("sector"),
            "reason": opp.get("gap_reason", "portfolio_diversification"),
        })
        freed -= alloc

    # Sort by absolute delta (biggest moves first)
    trades.sort(key=lambda t: abs(t.get("delta_pct", 0)), reverse=True)
    return trades[:MAX_TRADES]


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
    current_hhi = diagnosis.get("concentration", {}).get("hhi", 0)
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

    return {
        "current_hhi": current_hhi,
        "estimated_hhi_after": max(0, current_hhi - estimated_hhi_reduction),
        "hhi_improvement": estimated_hhi_reduction,
        "capital_freed": round(trim_total, 0),
        "new_positions": buy_count,
        "gaps_filled": gaps_filled,
        "gaps_remaining": [g for g in sector_gaps if g not in gaps_filled],
        "trade_count": len(trades),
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
        # Step 1: Diagnose
        diagnosis = _diagnose(user_id, region=region)
        total_value = diagnosis.get("portfolio_value", 0)

        if not total_value or diagnosis.get("position_count", 0) == 0:
            return {"ok": True, "diagnosis": diagnosis, "target_weights": [], "trades": [],
                    "impact": {}, "regime": diagnosis.get("regime_vulnerability", []),
                    "coverage": {}, "reason": "no_portfolio"}

        # Step 2: Target weights
        from .coverage_slots import get_user_holdings_by_weight
        holdings = get_user_holdings_by_weight(user_id, region=region)

        # Enrich with sector from screen_results
        try:
            eng = get_engine()
            with eng.connect() as conn:
                for h in holdings:
                    row = conn.execute(text(
                        "SELECT sector, industry FROM screen_results "
                        "WHERE symbol = :sym ORDER BY run_ts DESC LIMIT 1"
                    ), {"sym": h["symbol"]}).fetchone()
                    if row:
                        h["sector"] = row[0]
                        h["industry"] = row[1]
        except Exception:
            pass

        target_weights = _compute_target_weights(
            holdings=holdings,
            risk=diagnosis.get("_risk", {}),
            goals=diagnosis.get("goals", []),
        )

        # Step 3: Source opportunities
        from .coverage_slots import compute_user_coverage
        coverage = compute_user_coverage(user_id, region=region)

        # Step 4: Construct trades
        trades = _construct_trades(
            holdings=target_weights,
            opportunities=coverage.get("opportunities", []),
            total_value=total_value,
        )

        # Step 5: Impact projection
        impact = _project_impact(diagnosis, trades)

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
                }
                for h in target_weights
            ],
            "trades": trades,
            "impact": impact,
            "regime": diagnosis.get("regime_vulnerability", []),
            "coverage": {
                "used": coverage.get("used", 0),
                "cap": coverage.get("cap", 0),
            },
        }
    except Exception as e:
        log.exception("generate_portfolio_strategy failed: %s", e)
        return {"ok": False, "error": str(e)}
