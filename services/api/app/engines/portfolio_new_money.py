"""
New-Money Allocator — recommends where new contributions should go.

Analyzes current portfolio state (concentration, sector weights, overlap, diversification)
and recommends how to allocate a given amount of new money to improve the portfolio.

Key principle: recommends asset classes/sectors/broad ETFs, NOT individual stock picks.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from ..core.config import settings

log = logging.getLogger(__name__)

NEW_MONEY_ALLOCATOR_ENABLED = os.getenv(
    "NEW_MONEY_ALLOCATOR_ENABLED", "1"
).lower() in ("1", "true", "yes")

# ── Reference sector weights for a broadly diversified US equity portfolio ──
# Roughly based on S&P 500 sector weights (approximate).
_REFERENCE_SECTOR_WEIGHTS: dict[str, float] = {
    "Technology": 30.0,
    "Healthcare": 13.0,
    "Financials": 13.0,
    "Consumer Discretionary": 10.0,
    "Communication Services": 9.0,
    "Industrials": 8.0,
    "Consumer Staples": 6.0,
    "Energy": 4.0,
    "Utilities": 3.0,
    "Materials": 2.5,
    "Real Estate": 2.5,
}

# ── Vehicle suggestions by category ──
_VEHICLE_SUGGESTIONS: dict[str, str] = {
    "broad_us": "Broad US equity ETF (e.g., VTI, VOO, SPY)",
    "international": "Broad international equity ETF (e.g., VXUS, IXUS, VEA)",
    "Healthcare": "Healthcare sector ETF (e.g., VHT, XLV)",
    "Financials": "Financials sector ETF (e.g., VFH, XLF)",
    "Consumer Discretionary": "Consumer discretionary ETF (e.g., VCR, XLY)",
    "Communication Services": "Communication services ETF (e.g., VOX, XLC)",
    "Industrials": "Industrials sector ETF (e.g., VIS, XLI)",
    "Consumer Staples": "Consumer staples ETF (e.g., VDC, XLP)",
    "Energy": "Energy sector ETF (e.g., VDE, XLE)",
    "Utilities": "Utilities sector ETF (e.g., VPU, XLU)",
    "Materials": "Materials sector ETF (e.g., VAW, XLB)",
    "Real Estate": "Real estate ETF (e.g., VNQ, XLRE)",
    "Technology": "Technology sector ETF (e.g., VGT, XLK)",
    "bonds": "Broad bond ETF (e.g., BND, AGG)",
}


# ── ETF metadata for recommendation cards ──
# Hardcoded for common ETFs; covers all vehicles we recommend.
_ETF_METADATA: dict[str, dict] = {
    "VTI":  {"expense_ratio": 0.03, "dividend_yield": 1.3, "risk": "Moderate", "category": "Broad US Equity"},
    "VOO":  {"expense_ratio": 0.03, "dividend_yield": 1.3, "risk": "Moderate", "category": "S&P 500"},
    "SPY":  {"expense_ratio": 0.09, "dividend_yield": 1.3, "risk": "Moderate", "category": "S&P 500"},
    "VXUS": {"expense_ratio": 0.07, "dividend_yield": 3.1, "risk": "Moderate", "category": "International Equity"},
    "IXUS": {"expense_ratio": 0.07, "dividend_yield": 2.9, "risk": "Moderate", "category": "International Equity"},
    "VEA":  {"expense_ratio": 0.05, "dividend_yield": 3.2, "risk": "Moderate", "category": "Developed International"},
    "BND":  {"expense_ratio": 0.03, "dividend_yield": 4.1, "risk": "Low", "category": "US Bonds"},
    "AGG":  {"expense_ratio": 0.03, "dividend_yield": 4.0, "risk": "Low", "category": "US Bonds"},
    "VHT":  {"expense_ratio": 0.10, "dividend_yield": 1.3, "risk": "Moderate-High", "category": "Healthcare"},
    "XLV":  {"expense_ratio": 0.09, "dividend_yield": 1.5, "risk": "Moderate-High", "category": "Healthcare"},
    "VFH":  {"expense_ratio": 0.10, "dividend_yield": 1.8, "risk": "Moderate-High", "category": "Financials"},
    "XLF":  {"expense_ratio": 0.09, "dividend_yield": 1.6, "risk": "Moderate-High", "category": "Financials"},
    "VCR":  {"expense_ratio": 0.10, "dividend_yield": 0.7, "risk": "High", "category": "Consumer Discretionary"},
    "XLY":  {"expense_ratio": 0.09, "dividend_yield": 0.8, "risk": "High", "category": "Consumer Discretionary"},
    "VOX":  {"expense_ratio": 0.10, "dividend_yield": 0.8, "risk": "Moderate-High", "category": "Communication Services"},
    "XLC":  {"expense_ratio": 0.09, "dividend_yield": 0.7, "risk": "Moderate-High", "category": "Communication Services"},
    "VIS":  {"expense_ratio": 0.10, "dividend_yield": 1.4, "risk": "Moderate", "category": "Industrials"},
    "XLI":  {"expense_ratio": 0.09, "dividend_yield": 1.5, "risk": "Moderate", "category": "Industrials"},
    "VDC":  {"expense_ratio": 0.10, "dividend_yield": 2.5, "risk": "Low-Moderate", "category": "Consumer Staples"},
    "XLP":  {"expense_ratio": 0.09, "dividend_yield": 2.6, "risk": "Low-Moderate", "category": "Consumer Staples"},
    "VDE":  {"expense_ratio": 0.10, "dividend_yield": 3.2, "risk": "High", "category": "Energy"},
    "XLE":  {"expense_ratio": 0.09, "dividend_yield": 3.4, "risk": "High", "category": "Energy"},
    "VPU":  {"expense_ratio": 0.10, "dividend_yield": 3.0, "risk": "Low-Moderate", "category": "Utilities"},
    "XLU":  {"expense_ratio": 0.09, "dividend_yield": 3.1, "risk": "Low-Moderate", "category": "Utilities"},
    "VAW":  {"expense_ratio": 0.10, "dividend_yield": 1.6, "risk": "Moderate-High", "category": "Materials"},
    "XLB":  {"expense_ratio": 0.09, "dividend_yield": 1.7, "risk": "Moderate-High", "category": "Materials"},
    "VNQ":  {"expense_ratio": 0.12, "dividend_yield": 3.8, "risk": "Moderate-High", "category": "Real Estate"},
    "XLRE": {"expense_ratio": 0.09, "dividend_yield": 3.5, "risk": "Moderate-High", "category": "Real Estate"},
    "VGT":  {"expense_ratio": 0.10, "dividend_yield": 0.6, "risk": "High", "category": "Technology"},
    "XLK":  {"expense_ratio": 0.09, "dividend_yield": 0.7, "risk": "High", "category": "Technology"},
}


def _extract_primary_ticker(vehicle_str: str) -> str | None:
    """Extract the first ETF ticker from a vehicle suggestion string like 'Broad US (e.g., VTI, VOO)'."""
    import re
    match = re.search(r'\b([A-Z]{2,5})\b', vehicle_str.split("e.g.,")[-1] if "e.g.," in vehicle_str else "")
    return match.group(1) if match else None


def _load_etf_metadata_from_db(ticker: str) -> dict | None:
    """Try to load ETF metadata from the etf_reference table."""
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT expense_ratio, dividend_yield, risk_level
                FROM etf_reference WHERE symbol = :sym
            """), {"sym": ticker}).first()
            if row:
                return {
                    "ticker": ticker,
                    "expense_ratio": float(row[0]) if row[0] else 0.0,
                    "dividend_yield": float(row[1]) if row[1] else 0.0,
                    "risk_level": str(row[2]) if row[2] else "Moderate",
                }
    except Exception as e:
        log.debug("etf_reference lookup for %s failed: %s", ticker, e)
    return None


def _enrich_allocation_with_etf_metadata(alloc: dict) -> dict:
    """Add ETF metadata (expense_ratio, dividend_yield, risk) to an allocation dict.
    Tries DB first, falls back to hardcoded _ETF_METADATA."""
    ticker = _extract_primary_ticker(alloc.get("suggested_vehicle", ""))
    if not ticker:
        return alloc

    # Try DB first
    db_meta = _load_etf_metadata_from_db(ticker)
    if db_meta:
        alloc["etf_metadata"] = db_meta
        return alloc

    # Fallback to hardcoded
    if ticker in _ETF_METADATA:
        meta = _ETF_METADATA[ticker]
        alloc["etf_metadata"] = {
            "ticker": ticker,
            "expense_ratio": meta["expense_ratio"],
            "dividend_yield": meta["dividend_yield"],
            "risk_level": meta["risk"],
        }
    return alloc


def _safe_float(v, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        f = float(v)
        return f if f == f else default
    except (ValueError, TypeError):
        return default


def compute_new_money_allocation(
    user_id: str,
    amount: float,
    account_id: str | None = None,
    region: str = "us",
) -> dict:
    """
    Recommend where new money should go to improve the portfolio.
    Returns {"ok": True, "allocations": [...], "summary": {...}}.
    Never raises.
    """
    if not NEW_MONEY_ALLOCATOR_ENABLED:
        return {"ok": True, "allocations": [], "reason": "feature_disabled"}

    if amount <= 0:
        return {"ok": False, "error": "Amount must be positive."}

    uid = (user_id or "").strip()
    if not uid:
        return {"ok": True, "allocations": [], "reason": "no_user_id"}

    try:
        # --- Gather current portfolio state ---
        xray_data = _get_xray(uid, account_id, region)
        total_value = _get_total_value(uid, account_id, region)
        overlap_data = _get_overlap(uid, account_id)

        # If no portfolio data, give a sensible default
        if not xray_data or total_value <= 0:
            return _empty_portfolio_recommendation(amount)

        # --- Goal-aware bond carve-out ---
        bond_carveout = 0.0
        bond_alloc = None
        try:
            from .investment_goals import goal_adjusted_bond_pct
            goal_bond = goal_adjusted_bond_pct(uid)
            bond_pct = goal_bond.get("bond_pct", 0)
            if bond_pct > 0:
                bond_carveout = round(amount * bond_pct, 2)
                timeline_y = goal_bond.get("timeline_years", 0)
                bond_alloc = {
                    "category": "Fixed Income",
                    "suggested_vehicle": _VEHICLE_SUGGESTIONS["bonds"],
                    "amount": bond_carveout,
                    "pct_of_new_money": round(bond_pct * 100, 1),
                    "rationale": (
                        f"Your nearest goal is {timeline_y:.0f} years away. "
                        f"Allocating {bond_pct * 100:.0f}% to bonds reduces volatility "
                        f"as you approach your target."
                    ),
                    "impact": "Reduces portfolio volatility aligned with goal timeline.",
                    "tradeoff": "Lower expected returns vs. equities over long horizons.",
                    "assumption": f"Goal timeline of {timeline_y:.0f} years drives bond allocation.",
                }
                _enrich_allocation_with_etf_metadata(bond_alloc)
        except Exception as e:
            log.debug("Goal bond carveout skipped: %s", e)

        equity_amount = round(amount - bond_carveout, 2)

        # --- Identify improvement opportunities ---
        opportunities = _identify_opportunities(
            xray_data, overlap_data, total_value, equity_amount,
        )

        if not opportunities:
            # Portfolio is well-diversified — default recommendation
            default_alloc = {
                "category": "Broad Market",
                "suggested_vehicle": _VEHICLE_SUGGESTIONS["broad_us"],
                "amount": round(equity_amount, 2),
                "pct_of_new_money": round((1.0 - (bond_carveout / amount if amount else 0)) * 100, 1),
                "rationale": (
                    "Your portfolio is well-diversified. Adding to a broad market index "
                    "maintains your current balance."
                ),
                "impact": "Maintains existing diversification as portfolio grows.",
                "tradeoff": "No targeted improvement — maintains status quo.",
                "assumption": "Current portfolio allocation is close to your target.",
            }
            _enrich_allocation_with_etf_metadata(default_alloc)
            allocs = ([bond_alloc] if bond_alloc else []) + [default_alloc]
            return {
                "ok": True,
                "allocations": allocs,
                "summary": _build_summary(xray_data, total_value, amount),
            }

        # --- Allocate across top opportunities ---
        allocations = _allocate_amount(opportunities, equity_amount)

        # Enrich with ETF metadata
        for alloc in allocations:
            _enrich_allocation_with_etf_metadata(alloc)

        # Prepend bond carve-out if present
        if bond_alloc:
            allocations = [bond_alloc] + allocations

        return {
            "ok": True,
            "allocations": allocations,
            "summary": _build_summary(xray_data, total_value, amount),
        }

    except Exception as e:
        log.exception("compute_new_money_allocation failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Data gathering
# ---------------------------------------------------------------------------

def _get_xray(user_id: str, account_id: str | None, region: str) -> dict:
    try:
        from .portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id=user_id, account_id=account_id, region=region)
        if result.get("ok") and result.get("xray"):
            return result["xray"]
    except Exception as e:
        log.warning("new_money: xray fetch failed: %s", e)
    return {}


def _get_total_value(user_id: str, account_id: str | None, region: str) -> float:
    try:
        from .portfolio_metrics import compute_portfolio_metrics
        result = compute_portfolio_metrics(
            window="year", account_id=account_id, region=region, user_id=user_id,
        )
        if result.get("ok"):
            return _safe_float(result.get("total_value"))
    except Exception as e:
        log.warning("new_money: metrics fetch failed: %s", e)
    return 0.0


def _get_overlap(user_id: str, account_id: str | None) -> dict:
    try:
        from .portfolio_overlap import compute_portfolio_overlap
        result = compute_portfolio_overlap(user_id=user_id, account_id=account_id)
        if result.get("ok") and result.get("overlap"):
            return result["overlap"]
    except Exception as e:
        log.warning("new_money: overlap fetch failed: %s", e)
    return {}


# ---------------------------------------------------------------------------
# Opportunity identification
# ---------------------------------------------------------------------------

def _identify_opportunities(
    xray_data: dict,
    overlap_data: dict,
    total_value: float,
    amount: float,
) -> list[dict]:
    """
    Identify where new money would most improve the portfolio.
    Returns a list of opportunities sorted by impact score (highest first).
    """
    opportunities: list[dict] = []
    portfolio_after = total_value + amount

    sector_weights = {
        sw["sector"]: _safe_float(sw.get("weight"))
        for sw in xray_data.get("sector_weights", [])
        if sw.get("sector") != "Unknown"
    }

    # --- 1. Concentration dilution ---
    # If HHI is high, broad index reduces it
    hhi = _safe_float(xray_data.get("hhi"))
    if hhi > 1500:
        # Estimate HHI reduction from adding broad index
        impact_score = min(100, (hhi - 1500) / 20)  # Scale 0-100
        opportunities.append({
            "category": "Broad Market",
            "suggested_vehicle": _VEHICLE_SUGGESTIONS["broad_us"],
            "impact_score": impact_score,
            "rationale": (
                f"Your portfolio HHI is {hhi:.0f} (concentrated). "
                f"A broad index dilutes single-stock risk across 500+ companies."
            ),
            "impact": (
                f"Reduces concentration index from {hhi:.0f} toward the "
                f"S&P 500 baseline (~200)."
            ),
            "tradeoff": "Broad market exposure may dilute returns if your concentrated positions outperform.",
            "assumption": "Broad diversification reduces idiosyncratic risk over time.",
        })

    # --- 2. Missing/underweight sectors ---
    missing_sectors = xray_data.get("missing_sectors", [])
    for sector in missing_sectors[:2]:  # Top 2 missing sectors
        ref_weight = _REFERENCE_SECTOR_WEIGHTS.get(sector, 5.0)
        impact_score = ref_weight * 2  # Higher reference weight = more important to add
        vehicle = _VEHICLE_SUGGESTIONS.get(sector, f"{sector} sector ETF")
        opportunities.append({
            "category": sector,
            "suggested_vehicle": vehicle,
            "impact_score": impact_score,
            "rationale": (
                f"You have no exposure to {sector}, which is typically "
                f"~{ref_weight:.0f}% of a diversified portfolio."
            ),
            "impact": f"Adds {sector} exposure, filling a gap in your sector coverage.",
            "tradeoff": f"If {sector} underperforms, this allocation drags returns.",
            "assumption": f"Based on typical market-cap-weighted sector allocation (~{ref_weight:.0f}%).",
        })

    # --- 3. Underweight sectors (have exposure but <50% of reference) ---
    for sector, ref_weight in _REFERENCE_SECTOR_WEIGHTS.items():
        current_weight = sector_weights.get(sector, 0.0)
        if current_weight > 0 and current_weight < ref_weight * 0.5:
            gap = ref_weight - current_weight
            impact_score = gap * 1.5
            vehicle = _VEHICLE_SUGGESTIONS.get(sector, f"{sector} sector ETF")
            opportunities.append({
                "category": sector,
                "suggested_vehicle": vehicle,
                "impact_score": impact_score,
                "rationale": (
                    f"{sector} is {current_weight:.1f}% of your portfolio vs. "
                    f"~{ref_weight:.0f}% in a typical diversified portfolio."
                ),
                "impact": f"Moves {sector} closer to market-weight allocation.",
                "tradeoff": f"If {sector} continues underperforming, adding more locks in that exposure.",
                "assumption": f"Reference weight based on market-cap-weighted index (~{ref_weight:.0f}%).",
            })

    # --- 4. International diversification ---
    # Check if portfolio is heavily US-concentrated
    # Use position count and sector data as proxy (we don't have geography yet)
    # If all sector weights sum to ~100% and are all US sectors, suggest international
    total_sector_weight = sum(sector_weights.values())
    if total_sector_weight > 80:
        # Assume this is a mostly-US portfolio
        opportunities.append({
            "category": "International Equity",
            "suggested_vehicle": _VEHICLE_SUGGESTIONS["international"],
            "impact_score": 25.0,
            "rationale": (
                "Your portfolio appears heavily concentrated in US equities. "
                "Adding international exposure provides geographic diversification."
            ),
            "impact": "Reduces US-only concentration risk.",
            "tradeoff": "International markets may underperform US in any given period.",
            "assumption": "A diversified portfolio typically has 20-40% international exposure.",
        })

    # Sort by impact score (highest first) and take top 4
    opportunities.sort(key=lambda x: x.get("impact_score", 0), reverse=True)
    return opportunities[:4]


# ---------------------------------------------------------------------------
# Amount allocation
# ---------------------------------------------------------------------------

def _allocate_amount(opportunities: list[dict], amount: float) -> list[dict]:
    """
    Distribute the new money across identified opportunities.
    Uses impact-weighted allocation with a minimum threshold.
    """
    total_impact = sum(o.get("impact_score", 1) for o in opportunities)
    if total_impact <= 0:
        total_impact = len(opportunities)

    # Minimum allocation per opportunity: $250 or 10% of total, whichever is less
    min_alloc = min(250.0, amount * 0.10)

    allocations: list[dict] = []
    remaining = amount

    for opp in opportunities:
        if remaining <= 0:
            break

        # Impact-weighted share
        share = opp.get("impact_score", 1) / total_impact
        raw_amount = amount * share

        # Apply minimum threshold
        alloc_amount = max(raw_amount, min_alloc)
        alloc_amount = min(alloc_amount, remaining)
        alloc_amount = round(alloc_amount, 2)

        if alloc_amount < 50:  # Skip trivially small allocations
            continue

        remaining -= alloc_amount

        allocations.append({
            "category": opp["category"],
            "suggested_vehicle": opp["suggested_vehicle"],
            "amount": alloc_amount,
            "pct_of_new_money": round(alloc_amount / amount * 100, 1),
            "rationale": opp["rationale"],
            "impact": opp["impact"],
            "tradeoff": opp["tradeoff"],
            "assumption": opp["assumption"],
        })

    # If any remaining due to rounding, add to top allocation
    if remaining > 1 and allocations:
        allocations[0]["amount"] = round(allocations[0]["amount"] + remaining, 2)
        allocations[0]["pct_of_new_money"] = round(
            allocations[0]["amount"] / amount * 100, 1
        )

    return allocations


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _empty_portfolio_recommendation(amount: float) -> dict:
    """Recommendation for a user with no existing portfolio."""
    alloc_us = {
        "category": "Broad Market",
        "suggested_vehicle": _VEHICLE_SUGGESTIONS["broad_us"],
        "amount": round(amount * 0.70, 2),
        "pct_of_new_money": 70.0,
        "rationale": (
            "Starting with a broad US equity index gives you diversified "
            "exposure to the entire market in one position."
        ),
        "impact": "Instant diversification across 500+ companies and all sectors.",
        "tradeoff": "Less targeted than picking individual sectors, but much lower risk of missing.",
        "assumption": "Long-term equity investing favors broad diversification.",
    }
    alloc_intl = {
        "category": "International Equity",
        "suggested_vehicle": _VEHICLE_SUGGESTIONS["international"],
        "amount": round(amount * 0.30, 2),
        "pct_of_new_money": 30.0,
        "rationale": (
            "Adding international exposure from the start avoids "
            "home-country bias and provides geographic diversification."
        ),
        "impact": "Exposure to developed and emerging markets outside the US.",
        "tradeoff": "International markets may underperform US in any given period.",
        "assumption": "A diversified portfolio typically has 20-40% international exposure.",
    }
    _enrich_allocation_with_etf_metadata(alloc_us)
    _enrich_allocation_with_etf_metadata(alloc_intl)
    return {
        "ok": True,
        "allocations": [alloc_us, alloc_intl],
        "summary": {
            "total_value": 0,
            "new_money": amount,
            "hhi_before": 0,
            "hhi_after": 0,
            "top_sector_before": "N/A",
            "top_sector_weight_before": 0,
        },
    }


def _build_summary(xray_data: dict, total_value: float, amount: float) -> dict:
    """Build summary stats for the response."""
    sector_weights = xray_data.get("sector_weights", [])
    top_sector = sector_weights[0] if sector_weights else {}

    return {
        "total_value": round(total_value, 2),
        "new_money": round(amount, 2),
        "hhi_before": round(_safe_float(xray_data.get("hhi")), 0),
        "hhi_after": 0,  # Would need recalculation — omit for now
        "top_sector_before": top_sector.get("sector", "N/A"),
        "top_sector_weight_before": round(
            _safe_float(top_sector.get("weight")), 1
        ),
    }
