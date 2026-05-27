from __future__ import annotations

"""
Per-scenario numeric consistency (Phase 3 — desk-grade valuation audit).

A buy-side reviewer checks that a scenario's price isn't an average of methods
that wildly disagree, and that the sell-side price target the scenario leans on
hasn't silently drifted from the scenario's OWN fundamental work (DCF / forward
P/E / peer). We surface that as an advisory per-scenario signal:

  {status: "consistent" | "review" | "insufficient",
   method_dispersion_pct, consensus_divergence_pct, flags: [str]}

Computed deterministically from the already-persisted per-scenario method prices
+ blended price — so it is backfill-free (covers historical rows) and never
blocks. The bands are env-tunable; enforcement (reconciler retry) is a separate,
forward-only step gated by LA_NUMERIC_CONSISTENCY once the bands are calibrated.

Never raises.
"""

import os
import statistics
from typing import Any

# Fundamental (model/peer) methods — exclude consensus_pt, which is a borrowed
# sell-side number, not the scenario's own work.
_FUNDAMENTAL = ("dcf", "forward_pe", "peer")


def _band(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def compute_numeric_consistency(method_prices: Any, blended_price: Any = None) -> dict | None:
    """Assess one scenario's internal valuation consistency.

    `method_prices`: {dcf, forward_pe, peer, consensus_pt} (any may be None).
    Returns the consistency dict, or None when there's nothing to assess.

    Two checks:
      • method dispersion — (max-min)/min across the present method prices,
        flagged above LA_NUMERIC_DISPERSION_BAND (default 0.40).
      • consensus divergence — how far consensus_pt sits from the median of the
        scenario's fundamental methods, flagged above LA_NUMERIC_CONSENSUS_BAND
        (default 0.30). This catches the decoupled consensus_pt (bear→pt_low …)
        silently disagreeing with the scenario's own DCF/peer.
    """
    if not isinstance(method_prices, dict):
        return None
    vals: dict[str, float] = {}
    for k, v in method_prices.items():
        try:
            f = float(v)
            if f > 0:
                vals[k] = f
        except (TypeError, ValueError):
            continue
    if len(vals) < 2:
        return {
            "status": "insufficient",
            "method_dispersion_pct": None,
            "consensus_divergence_pct": None,
            "flags": [],
        }

    # Bands calibrated on 536 historical scenarios: method dispersion p50/p75/p90
    # = 52%/179%/428%, consensus divergence p50/p75/p90 = 29%/60%/119%. Defaults
    # target roughly the worst quartile so the advisory ⚠ flags genuinely
    # notable cases (e.g. CDE's broken miner DCF, 400%+ spread) rather than the
    # median. Env-tunable.
    disp_band = _band("LA_NUMERIC_DISPERSION_BAND", 1.50)
    cons_band = _band("LA_NUMERIC_CONSENSUS_BAND", 0.50)
    flags: list[str] = []

    prices = list(vals.values())
    lo, hi = min(prices), max(prices)
    dispersion = (hi - lo) / lo if lo > 0 else None
    if dispersion is not None and dispersion > disp_band:
        flags.append(
            f"Valuation methods disagree {dispersion:.0%} (${lo:,.0f}–${hi:,.0f}) — "
            f"the blended price averages over a wide spread."
        )

    fundamentals = [vals[k] for k in _FUNDAMENTAL if k in vals]
    consensus_div = None
    if fundamentals and "consensus_pt" in vals:
        fmed = statistics.median(fundamentals)
        if fmed > 0:
            consensus_div = abs(vals["consensus_pt"] - fmed) / fmed
            if consensus_div > cons_band:
                flags.append(
                    f"Sell-side PT (${vals['consensus_pt']:,.0f}) sits {consensus_div:.0%} "
                    f"from this scenario's own fundamental methods (median ${fmed:,.0f})."
                )

    return {
        "status": "review" if flags else "consistent",
        "method_dispersion_pct": round(dispersion, 3) if dispersion is not None else None,
        "consensus_divergence_pct": round(consensus_div, 3) if consensus_div is not None else None,
        "flags": flags,
    }


def attach_numeric_consistency(scenario_detail: dict | None) -> dict | None:
    """Given a scenario_detail block, attach numeric_consistency onto each
    per_scenario_assumptions[scen] from per_scenario_method_prices[scen] +
    per_scenario_blended_prices[scen]. Mutates + returns scenario_detail.
    Backfill-free; never raises."""
    if not isinstance(scenario_detail, dict):
        return scenario_detail
    psa = scenario_detail.get("per_scenario_assumptions")
    mp = scenario_detail.get("per_scenario_method_prices") or {}
    bp = scenario_detail.get("per_scenario_blended_prices") or {}
    if not isinstance(psa, dict):
        return scenario_detail
    for scen, bundle in psa.items():
        if not isinstance(bundle, dict):
            continue
        nc = compute_numeric_consistency(
            mp.get(scen) if isinstance(mp, dict) else None,
            bp.get(scen) if isinstance(bp, dict) else None,
        )
        if nc is not None:
            bundle["numeric_consistency"] = nc
    return scenario_detail
