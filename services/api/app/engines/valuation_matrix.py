"""Each method's valuation, stated separately, with what it assumed and what it claims.

The pipeline used to combine a DCF, a forward multiple, a PEG and the street's
price target into one number with hardcoded weights (0.35/0.25/0.15/0.25/0.10,
no stated basis anywhere) and publish that as the valuation. Two things were
wrong with it.

It was not more accurate. `methodology_accuracy` measures the blend at MAPE
1.260 against 0.464-0.544 for its own components — combining them roughly
tripled the error rather than reducing it.

And it buried the disagreement, which is the part a user cannot get anywhere
else. "Our DCF says -20%, the market's forward multiple says +4%, and here is
the assumption that separates them" is a more useful and more honest output than
a weighted average chosen to look believable.

So: publish the matrix. Every method keeps its own number, its own assumptions,
its own horizon, and its own track record where one exists. Consensus sits in a
`comparison` block beside our work rather than as an ingredient inside it —
its information is in the contrast, not in the average.

Engine pattern: returns `dict | None`, never raises.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

# Display names and what each method's number IS. `horizon_months = 0` means a
# present value — a claim about worth today, not about price on a date.
_METHOD_META: dict[str, dict[str, Any]] = {
    "dcf": {
        "label": "Discounted cash flow",
        "horizon_months": 0,
        "claims": "what the business is worth today, given the cash we think it makes",
    },
    "forward_pe": {
        "label": "Forward P/E",
        "horizon_months": 12,
        "claims": "where the price sits in a year if it trades on a normal multiple of expected earnings",
    },
    "peg": {
        "label": "Growth-adjusted P/E",
        "horizon_months": 12,
        "claims": "the same, adjusted for how fast earnings are growing",
    },
    "peer": {
        "label": "Peer multiples",
        "horizon_months": None,
        "claims": "what comparable companies trade at, applied to this one",
    },
    "segment_sotp": {
        "label": "Sum of the parts",
        "horizon_months": 0,
        "claims": "what the segments are worth valued separately, then added up",
    },
    "reverse_dcf": {
        "label": "Reverse DCF",
        "horizon_months": None,
        "claims": "what the current price already assumes about growth",
    },
}

# Keys in per_scenario_assumptions that belong to each method, so a reader sees
# the inputs that produced that number and not the whole bundle.
_METHOD_ASSUMPTION_KEYS: dict[str, tuple[str, ...]] = {
    "dcf": ("growth_cagr", "margin_y5", "terminal_growth", "wacc_risk_premium_bps"),
    "forward_pe": ("forward_pe_multiple",),
    "peg": ("forward_pe_multiple", "growth_cagr"),
    "peer": ("ev_ebitda_multiple", "peer_multiples"),
}

_SCENARIOS = ("bear", "base", "bull")


def _f(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _track_record(conn, family: str) -> dict:
    """What this method has been measured at, or an honest absence.

    Never invents a figure. A method with no resolved history says so — that is
    the point of replacing a conviction score the model asserted.
    """
    out: dict[str, Any] = {"measured": False, "note": "not yet measured"}
    if conn is None:
        return out
    try:
        row = conn.execute(text("""
            SELECT sum(sample_size), 
                   sum(mape * sample_size) / nullif(sum(sample_size), 0)
            FROM methodology_accuracy
            WHERE method_family = :fam AND mape IS NOT NULL
              AND scoring_basis = 'price_at_claimed_horizon'
        """), {"fam": family}).fetchone()
        if row and row[0] and row[0] >= 5:
            out = {
                "measured": True,
                "n": int(row[0]),
                "mean_abs_error_pct": round(float(row[1]) * 100, 1),
                "basis": "price at this method's own claimed horizon",
            }
    except Exception as e:
        log.debug("valuation_matrix: track record unavailable for %s: %s", family, e)
    return out


def _dcf_forecast_record(conn) -> dict:
    """The DCF is marked on its forecasts, not on price — a different ledger."""
    out: dict[str, Any] = {"measured": False, "note": "not yet measured"}
    if conn is None:
        return out
    try:
        row = conn.execute(text("""
            SELECT count(*), avg(abs(realised_growth_1y - growth_cagr))
            FROM forecast_assumptions
            WHERE scenario = 'base' AND realised_growth_1y IS NOT NULL
        """)).fetchone()
        if row and row[0] and row[0] >= 5:
            out = {
                "measured": True,
                "n": int(row[0]),
                "mean_abs_growth_error_pp": round(float(row[1]) * 100, 2),
                "basis": "revenue growth we forecast vs what the business delivered",
            }
    except Exception as e:
        log.debug("valuation_matrix: forecast record unavailable: %s", e)
    return out


def build_valuation_matrix(checklist: dict | None, spot: float | None, conn: Any = None) -> dict | None:
    """Assemble the per-method view from what the run already produced."""
    if not isinstance(checklist, dict):
        return None
    prices = checklist.get("per_scenario_method_prices")
    if not isinstance(prices, dict) or not prices:
        return None

    assumptions = checklist.get("per_scenario_assumptions") or {}
    limits = {}
    for entry in (checklist.get("modeling_frame") or {}).get("method_limits") or []:
        if isinstance(entry, dict) and entry.get("method"):
            limits[str(entry["method"]).lower()] = entry.get("why")

    # Which methods actually produced a number, in any scenario.
    #
    # `consensus_pt` is excluded here on purpose. It is the street's target,
    # not one of our methods, and it already appears in `comparison` below —
    # listing it in both made it read as an ingredient of our work, which is
    # the exact thing this module exists to stop.
    families: list[str] = []
    for scen in _SCENARIOS:
        for fam in (prices.get(scen) or {}):
            f = str(fam).lower()
            if f == "consensus_pt":
                continue
            if f not in families:
                families.append(f)

    methods = []
    for fam in families:
        meta = _METHOD_META.get(fam, {"label": fam, "horizon_months": None, "claims": None})
        by_scenario, vs_spot = {}, {}
        for scen in _SCENARIOS:
            p = _f((prices.get(scen) or {}).get(fam))
            if p is None:
                continue
            by_scenario[scen] = round(p, 2)
            if spot:
                vs_spot[scen] = round(p / spot - 1.0, 4)
        if not by_scenario:
            continue

        used = {}
        for scen in _SCENARIOS:
            a = assumptions.get(scen)
            if not isinstance(a, dict):
                continue
            keys = _METHOD_ASSUMPTION_KEYS.get(fam, ())
            picked = {k: a.get(k) for k in keys if a.get(k) is not None}
            if picked:
                used[scen] = picked

        record = _dcf_forecast_record(conn) if fam == "dcf" else _track_record(conn, fam)
        methods.append({
            "family": fam,
            "label": meta["label"],
            "claims": meta.get("claims"),
            "horizon_months": meta.get("horizon_months"),
            "by_scenario": by_scenario,
            "vs_spot": vs_spot or None,
            "assumptions": used or None,
            "limits": limits.get(fam),
            "track_record": record,
        })

    if not methods:
        return None

    # Consensus BESIDE the methods. Its information is in the contrast; folding
    # it into an average turns a comparison into an ingredient.
    comparison = None
    pt = _f(checklist.get("sell_side_pt"))
    if pt is None:
        # Fall back to the consensus target recorded per scenario, so pulling
        # it out of `methods` never loses it from the page entirely.
        pt = _f((prices.get("base") or {}).get("consensus_pt"))
    if pt:
        comparison = {
            "consensus_pt": {
                "mean": round(pt, 2),
                "low": _f(checklist.get("sell_side_pt_low")),
                "high": _f(checklist.get("sell_side_pt_high")),
                "vs_spot": round(pt / spot - 1.0, 4) if spot else None,
                "note": "what the street expects, shown for comparison — not blended into the above",
            }
        }

    return {
        "spot": round(spot, 2) if spot else None,
        "methods": methods,
        "comparison": comparison,
        "disagreement": _disagreement(methods, spot),
        # The informative replacement for the verdict label.
        "methods_vs_price": _methods_vs_price(methods, spot),
        "note": (
            "Each method is shown on its own terms. They are deliberately not "
            "averaged: a weighted blend of these measured roughly three times "
            "the error of its own components, and it hid the disagreement, "
            "which is the part worth reading."
        ),
    }


def _methods_vs_price(methods: list[dict], spot: float | None) -> dict | None:
    """Do our own methods reach today's price?

    This is the replacement for POSITIVE / NEUTRAL / NEGATIVE. That label
    carried no information: on the eight demo symbols every one came back
    NEUTRAL while their expected upside ran from -15.8% to +42.8%.

    The question it replaces it with is one our work can actually answer.
    The price implies a set of forward assumptions; each method, at its OWN
    assumptions, either reaches that price or does not. Three honest states —
    all below, all above, or split — and "split" is a real finding rather than
    a hedge: it says the methods disagree about direction, not degree.

    Deliberately excludes the street's target, which is not our work.
    """
    bases = [(m["family"], m["by_scenario"]["base"]) for m in methods
             if isinstance((m.get("by_scenario") or {}).get("base"), (int, float))
             and m.get("family") != "consensus_pt"]
    if not bases or not (isinstance(spot, (int, float)) and spot > 0):
        return None

    below = [f for f, p in bases if p < spot]
    above = [f for f, p in bases if p >= spot]
    if below and above:
        stance, label = "split", "Our methods disagree on whether the price is reachable"
    elif below:
        stance, label = "not_supported", "Our methods do not reach today's price"
    else:
        stance, label = "supported", "Our methods reach or exceed today's price"

    lo = min(p for _, p in bases)
    hi = max(p for _, p in bases)
    return {
        "stance": stance,
        "label": label,
        "n_below": len(below), "n_above": len(above),
        "methods_below": below, "methods_above": above,
        "low": round(lo, 2), "high": round(hi, 2), "spot": round(float(spot), 2),
        "basis": ("each method at its own assumptions, against the current price; "
                  "the street's target is excluded because it is not our work"),
    }


def _disagreement(methods: list[dict], spot: float | None) -> dict | None:
    """The spread between methods, made first-class instead of averaged away."""
    bases = [(m["family"], m["by_scenario"]["base"]) for m in methods
             if "base" in (m.get("by_scenario") or {})]
    if len(bases) < 2:
        return None
    lo_fam, lo = min(bases, key=lambda x: x[1])
    hi_fam, hi = max(bases, key=lambda x: x[1])
    if lo <= 0:
        return None
    return {
        "base_case_low": {"family": lo_fam, "price": round(lo, 2)},
        "base_case_high": {"family": hi_fam, "price": round(hi, 2)},
        "spread_pct": round(hi / lo - 1.0, 4),
        "straddles_spot": bool(spot and lo <= spot <= hi),
        "note": (
            "The gap between the widest pair is the live question on this name; "
            "where it straddles the market price, the methods disagree about "
            "direction, not just degree."
        ),
    }
