"""S&P 500 sector weights (GICS).

Static reference snapshot used by `/portfolio/macro-exposure` to compute
the benchmark's macro elasticity. Weights refreshed quarterly from
public sector-fund composition (SPY / VOO equivalents). Snapshot as of
2026-04 — close enough for institutional-grade comparison without
needing a live feed.
"""
from __future__ import annotations


# Approximate S&P 500 GICS sector weights as of 2026-04. Sums to ~100%
# (rounding). Used to compute the benchmark's weighted macro elasticity.
SP500_SECTOR_WEIGHTS: dict[str, float] = {
    "Information Technology": 31.0,
    "Communication Services": 9.0,
    "Consumer Discretionary": 10.5,
    "Health Care": 11.0,
    "Financials": 13.5,
    "Industrials": 8.0,
    "Consumer Staples": 5.5,
    "Energy": 3.5,
    "Utilities": 2.5,
    "Real Estate": 2.0,
    "Materials": 2.0,
}


def benchmark_weighted_elasticity() -> float:
    """Compute the S&P 500's weighted macro elasticity using the same
    SECTOR_ELASTICITY table as the per-portfolio computation."""
    from app.engines.macro_regime import SECTOR_ELASTICITY

    total_weight = 0.0
    weighted = 0.0
    for sector, weight in SP500_SECTOR_WEIGHTS.items():
        elasticity = SECTOR_ELASTICITY.get(sector, 0.7)
        weighted += weight * elasticity
        total_weight += weight
    if total_weight <= 0:
        return 0.7  # fallback mid-band
    return weighted / total_weight
