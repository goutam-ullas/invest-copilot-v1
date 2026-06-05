"""Dealer gamma exposure computation from Polygon options snapshots.

Dealers (market makers) are typically short whatever retail/institutions
buy. When dealers are net short gamma, they must buy on rallies and sell
on dips — amplifying moves. When net long gamma, they do the opposite —
dampening moves. The "gamma flip point" is the price where net gamma
crosses zero: a price magnet that attracts or repels.

Engine pattern: returns dict | None, never raises.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


def compute_dealer_gamma(
    contracts: list[dict[str, Any]],
    underlying_price: float | None = None,
) -> dict[str, Any] | None:
    """Pure computation from a list of option contract dicts.

    Each contract dict should have at minimum:
      - details.contract_type: "call" | "put"
      - details.strike_price: float
      - open_interest: int
      - greeks.gamma: float (optional — skip contract if missing)

    Returns aggregated dealer gamma metrics or None if insufficient data.
    """
    if not contracts or not underlying_price or underlying_price <= 0:
        return None

    ladder: dict[float, float] = {}
    total_gamma = 0.0
    contract_count = 0

    for c in contracts:
        details = c.get("details") or {}
        greeks = c.get("greeks") or {}
        gamma = greeks.get("gamma")
        oi = c.get("open_interest", 0)
        strike = details.get("strike_price")
        contract_type = (details.get("contract_type") or "").lower()

        if gamma is None or gamma == 0 or oi <= 0 or strike is None:
            continue

        # Dealer gamma = -1 × OI × gamma × 100 (shares/contract) × spot
        # Negative because dealers are short what retail is long.
        # For puts: gamma effect is inverted (put gamma dampens differently).
        multiplier = -1.0 if contract_type == "call" else 1.0
        dealer_gamma_usd = multiplier * oi * gamma * 100 * underlying_price

        total_gamma += dealer_gamma_usd
        ladder[strike] = ladder.get(strike, 0.0) + dealer_gamma_usd
        contract_count += 1

    if contract_count < 5:
        return None

    # Build sorted ladder
    sorted_strikes = sorted(ladder.keys())
    gamma_ladder = [
        {"strike": s, "gamma_usd": round(ladder[s])}
        for s in sorted_strikes
        if abs(ladder[s]) > 1000  # filter noise
    ]

    # Find flip point — where cumulative gamma crosses zero
    flip_point = None
    cumulative = 0.0
    prev_sign = None
    for s in sorted_strikes:
        cumulative += ladder[s]
        curr_sign = 1 if cumulative >= 0 else -1
        if prev_sign is not None and curr_sign != prev_sign:
            flip_point = s
            break
        prev_sign = curr_sign

    # Label
    if total_gamma > 0:
        gamma_label = "positive_gamma"
        summary = f"Dealers are long gamma — expect dampened moves. Flip at ${flip_point:.0f}" if flip_point else "Dealers are long gamma — expect dampened, mean-reverting price action"
    else:
        gamma_label = "negative_gamma"
        summary = f"Dealers are short gamma — expect amplified moves around ${flip_point:.0f}" if flip_point else "Dealers are short gamma — expect amplified, momentum-driven moves"

    return {
        "net_gamma_usd": round(total_gamma),
        "gamma_label": gamma_label,
        "flip_point": round(flip_point, 2) if flip_point else None,
        "gamma_ladder": gamma_ladder[:20],  # top 20 strikes
        "contracts_used": contract_count,
        "positioning_summary": summary,
        "underlying_price": underlying_price,
    }


def fetch_dealer_gamma(symbol: str) -> dict[str, Any] | None:
    """Fetch options snapshot from Polygon and compute dealer gamma.

    Uses the same Polygon endpoint as iv_surface.py — no new API dependency.
    Returns None on failure or missing data. Never raises.
    """
    try:
        from ..integrations.polygon import get_options_snapshot

        snapshot = get_options_snapshot(symbol)
        if not snapshot:
            return None

        results = snapshot.get("results", [])
        if not results:
            return None

        # Extract underlying price from first contract or snapshot
        underlying_price = None
        for r in results:
            up = (r.get("underlying_asset") or {}).get("price")
            if up and up > 0:
                underlying_price = float(up)
                break

        if not underlying_price:
            # Try day.close from first contract
            for r in results:
                day = r.get("day") or {}
                if day.get("close") and day["close"] > 0:
                    underlying_price = float(day["close"])
                    break

        if not underlying_price:
            return None

        result = compute_dealer_gamma(results, underlying_price)
        if result:
            result["symbol"] = symbol
            result["source"] = "polygon_options_snapshot"
        return result

    except Exception as e:
        log.warning("fetch_dealer_gamma(%s) failed: %s", symbol, e)
        return None
