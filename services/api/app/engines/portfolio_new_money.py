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

NEW_MONEY_OVERLAP_AWARE_ENABLED = os.getenv(
    "NEW_MONEY_OVERLAP_AWARE_ENABLED", "1"
).lower() in ("1", "true", "yes")

# ── Reference sector weights for a broadly diversified US equity portfolio ──
# Roughly based on S&P 500 sector weights (approximate).
_REFERENCE_SECTOR_WEIGHTS: dict[str, float] = {
    "Technology": 30.0,
    "Healthcare": 13.0,
    "Financial Services": 13.0,
    "Consumer Cyclical": 10.0,
    "Communication Services": 9.0,
    "Industrials": 8.0,
    "Consumer Defensive": 6.0,
    "Energy": 4.0,
    "Utilities": 3.0,
    "Basic Materials": 2.5,
    "Real Estate": 2.5,
}

# ── Vehicle suggestions by category ──
_VEHICLE_SUGGESTIONS: dict[str, str] = {
    "broad_us": "Broad US equity ETF (e.g., VTI, VOO, SPY)",
    "international": "Broad international equity ETF (e.g., VXUS, IXUS, VEA)",
    "Healthcare": "Healthcare sector ETF (e.g., VHT, XLV)",
    "Financial Services": "Financial services sector ETF (e.g., VFH, XLF)",
    "Consumer Cyclical": "Consumer cyclical sector ETF (e.g., VCR, XLY)",
    "Communication Services": "Communication services ETF (e.g., VOX, XLC)",
    "Industrials": "Industrials sector ETF (e.g., VIS, XLI)",
    "Consumer Defensive": "Consumer defensive sector ETF (e.g., VDC, XLP)",
    "Energy": "Energy sector ETF (e.g., VDE, XLE)",
    "Utilities": "Utilities sector ETF (e.g., VPU, XLU)",
    "Basic Materials": "Basic materials sector ETF (e.g., VAW, XLB)",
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
    "VFH":  {"expense_ratio": 0.10, "dividend_yield": 1.8, "risk": "Moderate-High", "category": "Financial Services"},
    "XLF":  {"expense_ratio": 0.09, "dividend_yield": 1.6, "risk": "Moderate-High", "category": "Financial Services"},
    "VCR":  {"expense_ratio": 0.10, "dividend_yield": 0.7, "risk": "High", "category": "Consumer Cyclical"},
    "XLY":  {"expense_ratio": 0.09, "dividend_yield": 0.8, "risk": "High", "category": "Consumer Cyclical"},
    "VOX":  {"expense_ratio": 0.10, "dividend_yield": 0.8, "risk": "Moderate-High", "category": "Communication Services"},
    "XLC":  {"expense_ratio": 0.09, "dividend_yield": 0.7, "risk": "Moderate-High", "category": "Communication Services"},
    "VIS":  {"expense_ratio": 0.10, "dividend_yield": 1.4, "risk": "Moderate", "category": "Industrials"},
    "XLI":  {"expense_ratio": 0.09, "dividend_yield": 1.5, "risk": "Moderate", "category": "Industrials"},
    "VDC":  {"expense_ratio": 0.10, "dividend_yield": 2.5, "risk": "Low-Moderate", "category": "Consumer Defensive"},
    "XLP":  {"expense_ratio": 0.09, "dividend_yield": 2.6, "risk": "Low-Moderate", "category": "Consumer Defensive"},
    "VDE":  {"expense_ratio": 0.10, "dividend_yield": 3.2, "risk": "High", "category": "Energy"},
    "XLE":  {"expense_ratio": 0.09, "dividend_yield": 3.4, "risk": "High", "category": "Energy"},
    "VPU":  {"expense_ratio": 0.10, "dividend_yield": 3.0, "risk": "Low-Moderate", "category": "Utilities"},
    "XLU":  {"expense_ratio": 0.09, "dividend_yield": 3.1, "risk": "Low-Moderate", "category": "Utilities"},
    "VAW":  {"expense_ratio": 0.10, "dividend_yield": 1.6, "risk": "Moderate-High", "category": "Basic Materials"},
    "XLB":  {"expense_ratio": 0.09, "dividend_yield": 1.7, "risk": "Moderate-High", "category": "Basic Materials"},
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
                "summary": _build_summary(xray_data, total_value, amount, allocs),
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
            "summary": _build_summary(xray_data, total_value, amount, allocations),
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

    # Build top-holdings context for portfolio-specific rationales
    conc = xray_data.get("concentration", {})
    top_holding = conc.get("max_single", {})
    top_holding_sym = top_holding.get("symbol", "")
    top_holding_pct = _safe_float(top_holding.get("weight_pct"))
    top_5_pct = _safe_float(conc.get("top_5_weight"))

    # --- 1. Concentration dilution ---
    # If HHI is high, broad index reduces it
    # Prefer look-through HHI (ETF decomposition) over raw position HHI
    _conc = xray_data.get("concentration", {})
    _lt = _conc.get("look_through") or {}
    hhi = _safe_float(_lt.get("effective_hhi") or _conc.get("hhi") or xray_data.get("hhi"))
    if hhi > 1500:
        hhi_label = _lt.get("effective_hhi_label") or _conc.get("hhi_label") or xray_data.get("hhi_label", "High")
        # Estimate HHI reduction from adding broad index
        impact_score = min(100, (hhi - 1500) / 20)  # Scale 0-100
        # Portfolio-specific rationale
        conc_detail = ""
        if top_holding_sym and top_holding_pct > 10:
            conc_detail = (
                f" Your largest position ({top_holding_sym}) is {top_holding_pct:.0f}% "
                f"of your portfolio."
            )
        elif top_5_pct > 60:
            conc_detail = f" Your top 5 holdings are {top_5_pct:.0f}% of your portfolio."
        opportunities.append({
            "category": "Broad Market",
            "suggested_vehicle": _VEHICLE_SUGGESTIONS["broad_us"],
            "impact_score": impact_score,
            "rationale": (
                f"Your portfolio concentration is {hhi_label} (HHI {hhi:.0f}).{conc_detail} "
                f"A broad index dilutes single-stock risk across 500+ companies."
            ),
            "impact": (
                f"Reduces concentration index from {hhi:.0f} toward the "
                f"S&P 500 baseline (~200)."
            ),
            "tradeoff": "Broad market exposure may dilute returns if your concentrated positions outperform.",
            "assumption": "Broad diversification reduces idiosyncratic risk over time.",
        })

    # --- 2. Overlap consolidation (P2.1) ---
    if NEW_MONEY_OVERLAP_AWARE_ENABLED and overlap_data:
        pairwise = overlap_data.get("pairwise", [])
        for pair in pairwise:
            overlap_pct = _safe_float(pair.get("overlap_pct"))
            if overlap_pct >= 70:
                fund_a = pair.get("symbol_a", "")
                fund_b = pair.get("symbol_b", "")
                # Pick the lower-expense-ratio fund if we have metadata
                meta_a = _ETF_METADATA.get(fund_a, {})
                meta_b = _ETF_METADATA.get(fund_b, {})
                er_a = meta_a.get("expense_ratio", 999)
                er_b = meta_b.get("expense_ratio", 999)
                keep_fund = fund_a if er_a <= er_b else fund_b
                drop_fund = fund_b if keep_fund == fund_a else fund_a
                impact_score = overlap_pct * 0.5
                opportunities.append({
                    "category": "Consolidate Redundant Holdings",
                    "suggested_vehicle": f"Redirect contributions to {keep_fund} (instead of {drop_fund})",
                    "impact_score": impact_score,
                    "rationale": (
                        f"You hold {fund_a} and {fund_b} with {overlap_pct:.0f}% overlap. "
                        f"They provide nearly identical exposure — contributing to both wastes fees and creates false diversification."
                    ),
                    "impact": f"Simplifies portfolio, reduces redundancy, same effective exposure.",
                    "tradeoff": "Slightly less vehicle diversification, but underlying exposure is unchanged.",
                    "assumption": f"Based on {overlap_pct:.0f}% overlap between {fund_a} and {fund_b}.",
                })
                break  # Only one consolidation suggestion at a time

    # --- 3. Missing sectors ---
    missing_sectors = xray_data.get("missing_sectors", [])
    for sector in missing_sectors[:2]:  # Top 2 missing sectors
        ref_weight = _REFERENCE_SECTOR_WEIGHTS.get(sector, 5.0)
        impact_score = ref_weight * 2  # Higher reference weight = more important to add
        vehicle = _VEHICLE_SUGGESTIONS.get(sector, f"{sector} sector ETF")
        # Portfolio-specific: mention what they DO have
        top_sector = ""
        if sector_weights:
            biggest = max(sector_weights, key=sector_weights.get)
            biggest_pct = sector_weights[biggest]
            if biggest_pct > 25:
                top_sector = f" (your portfolio is {biggest_pct:.0f}% {biggest})"
        opportunities.append({
            "category": sector,
            "suggested_vehicle": vehicle,
            "impact_score": impact_score,
            "rationale": (
                f"You have 0% exposure to {sector}, which is typically "
                f"~{ref_weight:.0f}% of a diversified portfolio{top_sector}."
            ),
            "impact": f"Adds {sector} exposure, filling a gap in your sector coverage.",
            "tradeoff": f"If {sector} underperforms, this allocation drags returns.",
            "assumption": f"Based on typical market-cap-weighted sector allocation (~{ref_weight:.0f}%).",
        })

    # --- 4. Underweight sectors (have exposure but <50% of reference) ---
    for sector, ref_weight in _REFERENCE_SECTOR_WEIGHTS.items():
        current_weight = sector_weights.get(sector, 0.0)
        if current_weight > 0 and current_weight < ref_weight * 0.5:
            gap = ref_weight - current_weight
            impact_score = gap * 1.5
            vehicle = _VEHICLE_SUGGESTIONS.get(sector, f"{sector} sector ETF")
            # Portfolio-specific: projected weight after contribution
            projected_pct = (
                (current_weight / 100 * total_value + amount * (gap / 100))
                / (total_value + amount) * 100
            ) if total_value > 0 else current_weight
            opportunities.append({
                "category": sector,
                "suggested_vehicle": vehicle,
                "impact_score": impact_score,
                "rationale": (
                    f"{sector} is {current_weight:.1f}% of your portfolio vs. "
                    f"~{ref_weight:.0f}% in a typical diversified portfolio."
                ),
                "impact": (
                    f"Moves {sector} from {current_weight:.1f}% toward "
                    f"{ref_weight:.0f}% market weight."
                ),
                "tradeoff": f"If {sector} continues underperforming, adding more locks in that exposure.",
                "assumption": f"Reference weight based on market-cap-weighted index (~{ref_weight:.0f}%).",
            })

    # --- 5. International diversification ---
    total_sector_weight = sum(sector_weights.values())
    if total_sector_weight > 80:
        geo_weights = xray_data.get("geography_weights", [])
        us_pct = 100.0
        for gw in geo_weights:
            if gw.get("country") == "United States":
                us_pct = _safe_float(gw.get("weight_pct", 100))
                break
        if us_pct > 80:
            opportunities.append({
                "category": "International Equity",
                "suggested_vehicle": _VEHICLE_SUGGESTIONS["international"],
                "impact_score": 25.0,
                "rationale": (
                    f"Your portfolio is {us_pct:.0f}% US equities. "
                    f"Adding international exposure reduces geographic concentration."
                ),
                "impact": "Provides exposure to developed and emerging markets outside the US.",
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


def _build_summary(
    xray_data: dict,
    total_value: float,
    amount: float,
    allocations: list[dict] | None = None,
) -> dict:
    """Build summary stats with before/after impact preview."""
    sector_weights_list = xray_data.get("sector_weights", [])
    top_sector = sector_weights_list[0] if sector_weights_list else {}
    # Prefer look-through HHI (ETF decomposition) over raw position HHI
    _conc_s = xray_data.get("concentration", {})
    _lt_s = _conc_s.get("look_through") or {}
    hhi_before = round(_safe_float(_lt_s.get("effective_hhi") or _conc_s.get("hhi") or xray_data.get("hhi")), 0)
    top_sector_name = top_sector.get("sector", "N/A")
    top_sector_weight = _safe_float(top_sector.get("weight"))

    summary = {
        "total_value": round(total_value, 2),
        "new_money": round(amount, 2),
        "hhi_before": hhi_before,
        "hhi_after": 0,
        "top_sector_before": top_sector_name,
        "top_sector_weight_before": round(top_sector_weight, 1),
        "top_sector_weight_after": 0.0,
        "concentration_change": "",
    }

    # --- Post-contribution impact preview (P2.2) ---
    if total_value > 0 and allocations:
        portfolio_after = total_value + amount

        # Estimate top-sector weight after contribution
        # Assume contributions go to categories, not the top sector (unless explicitly)
        top_sector_value = total_value * top_sector_weight / 100
        # Check if any allocation goes to the top sector
        top_sector_addition = 0.0
        for alloc in allocations:
            if alloc.get("category", "").lower() == top_sector_name.lower():
                top_sector_addition += alloc.get("amount", 0)
        top_sector_after = (top_sector_value + top_sector_addition) / portfolio_after * 100
        summary["top_sector_weight_after"] = round(top_sector_after, 1)

        # Estimate HHI after: approximate by diluting all positions proportionally
        # and adding new money to broad categories
        conc = xray_data.get("concentration", {})
        position_count = conc.get("position_count", 1) or 1
        # Rough HHI estimate: existing positions diluted by portfolio growth
        dilution_factor = (total_value / portfolio_after) ** 2
        hhi_after = hhi_before * dilution_factor
        # New position(s) add to HHI
        n_allocs = len(allocations)
        if n_allocs > 0:
            avg_new_pct = (amount / portfolio_after * 100) / n_allocs
            hhi_after += n_allocs * (avg_new_pct ** 2)
        hhi_after = round(hhi_after, 0)
        summary["hhi_after"] = hhi_after

        # Human-readable change description
        def _hhi_label(hhi: float) -> str:
            if hhi > 2500:
                return "Very High"
            elif hhi > 1500:
                return "High"
            elif hhi > 1000:
                return "Moderate"
            return "Low"

        label_before = _hhi_label(hhi_before)
        label_after = _hhi_label(hhi_after)
        if label_before != label_after:
            summary["concentration_change"] = (
                f"Concentration drops from {hhi_before:.0f} ({label_before}) "
                f"to {hhi_after:.0f} ({label_after})"
            )
        elif hhi_after < hhi_before:
            summary["concentration_change"] = (
                f"Concentration drops from {hhi_before:.0f} to {hhi_after:.0f} ({label_after})"
            )

    return summary
