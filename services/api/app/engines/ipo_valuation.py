"""S-1-fed DCF for IPOs — intrinsic value without multi-year XBRL.

The standard forward_model needs 3+ years of XBRL (company_facts), which a fresh
IPO does not have. This computes a deterministic DCF + reverse-DCF + a
3-scenario, probability-weighted fair value directly from the S-1
`financials_summary`, so IPO research carries a real intrinsic-value anchor
instead of a single P/S multiple vs a sector median.

Deterministic, no LLM. Every entry point returns `dict | None` and never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# Tunables — sensible defaults for a newly-public company; all env-overridable.
IPO_DCF_WACC = float(os.getenv("IPO_DCF_WACC", "0.11"))               # newly-public discount rate
IPO_DCF_TERMINAL_GROWTH = float(os.getenv("IPO_DCF_TERMINAL_GROWTH", "0.025"))
IPO_DCF_YEARS = int(os.getenv("IPO_DCF_YEARS", "7"))                  # explicit projection horizon
IPO_DCF_MATURE_FCF_MARGIN = float(os.getenv("IPO_DCF_MATURE_FCF_MARGIN", "0.15"))
# Probability-weighted scenarios — IPOs skew to underperformance, so the base
# rate tilts slightly bearish. Tunable per-symbol later (P1.3+).
_SCENARIO_PROBS = {"bear": 0.30, "base": 0.45, "bull": 0.25}


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _dcf_value_per_share(
    rev0: float,
    start_growth: float,
    start_fcf_margin: float,
    mature_fcf_margin: float,
    wacc: float,
    terminal_growth: float,
    years: int,
    net_debt: float,
    shares: float,
) -> float | None:
    """One DCF path → equity value per share.

    Revenue grows from `start_growth`, decaying linearly toward `terminal_growth`
    across the horizon. FCF margin ramps linearly from `start_fcf_margin` (often
    negative for a growth IPO) to `mature_fcf_margin`. Discount the explicit FCFs
    + a Gordon terminal value, subtract net debt, divide by shares.
    """
    if not rev0 or rev0 <= 0 or not shares or shares <= 0:
        return None
    if wacc <= terminal_growth:
        return None
    pv = 0.0
    rev = rev0
    for t in range(1, years + 1):
        # growth decays from start → terminal over the horizon
        g = terminal_growth + (start_growth - terminal_growth) * (1 - (t - 1) / max(years - 1, 1))
        rev = rev * (1 + g)
        # margin ramps from start → mature
        m = start_fcf_margin + (mature_fcf_margin - start_fcf_margin) * (t / years)
        fcf = rev * m
        pv += fcf / ((1 + wacc) ** t)
    fcf_n = rev * mature_fcf_margin
    tv = fcf_n * (1 + terminal_growth) / (wacc - terminal_growth)
    pv += tv / ((1 + wacc) ** years)
    equity = pv - (net_debt or 0.0)
    return equity / shares


def _derive_inputs(financials: dict[str, Any] | None, shares_outstanding: float | None):
    """Pull the DCF inputs out of the S-1 financials_summary. Returns a dict or
    None when the minimum (revenue + shares) isn't present."""
    fin = financials or {}
    rev0 = _f(fin.get("revenue_latest_fy"))
    shares = _f(shares_outstanding)
    if not rev0 or rev0 <= 0 or not shares or shares <= 0:
        return None

    # Starting growth: explicit pct, else derived from prior FY, else a default.
    g0 = _f(fin.get("revenue_growth_pct"))
    if g0 is not None and abs(g0) > 1.5:
        g0 = g0 / 100.0  # tolerate "30" meaning 30%
    if g0 is None:
        prior = _f(fin.get("revenue_prior_fy"))
        if prior and prior > 0:
            g0 = (rev0 - prior) / prior
    if g0 is None:
        g0 = 0.15
    g0 = _clamp(g0, -0.20, 0.60)

    # Starting FCF margin: explicit FCF, else net margin, else operating margin.
    fcf = _f(fin.get("free_cash_flow"))
    ni = _f(fin.get("net_income_latest_fy"))
    op_m = _f(fin.get("operating_margin_pct"))
    if op_m is not None and abs(op_m) > 1.5:
        op_m = op_m / 100.0
    if fcf is not None:
        start_margin = fcf / rev0
    elif ni is not None:
        start_margin = ni / rev0
    elif op_m is not None:
        start_margin = op_m
    else:
        start_margin = -0.05
    start_margin = _clamp(start_margin, -0.60, 0.40)

    cash = _f(fin.get("cash_and_equivalents")) or 0.0
    debt = _f(fin.get("total_debt")) or 0.0
    net_debt = debt - cash

    return {
        "rev0": rev0,
        "shares": shares,
        "start_growth": g0,
        "start_fcf_margin": start_margin,
        "net_debt": net_debt,
    }


def _reverse_dcf_growth(
    inp: dict[str, Any], current_price: float, mature_fcf_margin: float
) -> float | None:
    """Back-solve the constant starting revenue growth that makes the base-case
    DCF equal the current price (the growth the market is pricing in). Binary
    search on start_growth; returns the implied CAGR or None."""
    if not current_price or current_price <= 0:
        return None

    def price_at(g: float) -> float | None:
        return _dcf_value_per_share(
            inp["rev0"], g, inp["start_fcf_margin"], mature_fcf_margin,
            IPO_DCF_WACC, IPO_DCF_TERMINAL_GROWTH, IPO_DCF_YEARS,
            inp["net_debt"], inp["shares"],
        )

    lo, hi = -0.20, 1.50
    p_lo, p_hi = price_at(lo), price_at(hi)
    if p_lo is None or p_hi is None:
        return None
    # price increases with growth; if current price is outside the bracket, clamp.
    if current_price <= p_lo:
        return lo
    if current_price >= p_hi:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        pm = price_at(mid)
        if pm is None:
            return None
        if pm < current_price:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 4)


def compute_ipo_dcf(
    financials: dict[str, Any] | None,
    shares_outstanding: float | None,
    current_price: float | None,
    sector: str | None = None,
) -> dict[str, Any] | None:
    """S-1-fed DCF + reverse-DCF + 3-scenario probability-weighted fair value.

    Returns None when the S-1 lacks the minimum inputs (revenue + shares).
    """
    try:
        inp = _derive_inputs(financials, shares_outstanding)
        if inp is None:
            return None

        # Three scenarios differ in starting growth, mature FCF margin, and WACC.
        specs = {
            "bear": {"g": inp["start_growth"] * 0.5, "margin": IPO_DCF_MATURE_FCF_MARGIN * 0.55, "wacc": IPO_DCF_WACC + 0.02},
            "base": {"g": inp["start_growth"], "margin": IPO_DCF_MATURE_FCF_MARGIN, "wacc": IPO_DCF_WACC},
            "bull": {"g": min(inp["start_growth"] * 1.3, 0.60), "margin": IPO_DCF_MATURE_FCF_MARGIN * 1.45, "wacc": IPO_DCF_WACC - 0.01},
        }
        scenarios: dict[str, Any] = {}
        for name, s in specs.items():
            val = _dcf_value_per_share(
                inp["rev0"], s["g"], inp["start_fcf_margin"], s["margin"],
                s["wacc"], IPO_DCF_TERMINAL_GROWTH, IPO_DCF_YEARS,
                inp["net_debt"], inp["shares"],
            )
            scenarios[name] = {
                "price": round(val, 2) if val is not None else None,
                "start_growth": round(s["g"], 4),
                "mature_fcf_margin": round(s["margin"], 4),
                "wacc": round(s["wacc"], 4),
                "probability": _SCENARIO_PROBS[name],
            }

        base_price = scenarios["base"]["price"]
        if base_price is None:
            return None

        # Probability-weighted expected price.
        expected = 0.0
        wsum = 0.0
        for name, sc in scenarios.items():
            if sc["price"] is not None:
                expected += sc["price"] * sc["probability"]
                wsum += sc["probability"]
        expected_price = round(expected / wsum, 2) if wsum > 0 else base_price

        cur = _f(current_price)
        reverse_growth = _reverse_dcf_growth(inp, cur, IPO_DCF_MATURE_FCF_MARGIN) if cur else None
        upside_pct = round((expected_price - cur) / cur, 4) if cur and cur > 0 else None

        # DCF reliability. A forward DCF cannot value a pre-profitable, extreme-
        # growth/optionality name (a generic model implies absurd downside —
        # SpaceX $5 vs $135). When unreliable, the card must LEAD with the
        # reverse-DCF (what growth the price implies), not the point estimate,
        # and callers must NOT override the verdict with the DCF expected_price.
        pre_profitable = inp["start_fcf_margin"] <= 0
        reverse_hit_ceiling = reverse_growth is not None and reverse_growth >= 1.49
        reliable = (not pre_profitable) and (not reverse_hit_ceiling)
        reasons: list[str] = []
        if pre_profitable:
            reasons.append(
                "pre-profitable (negative current FCF margin) — a DCF can't "
                "capture the optionality the price reflects"
            )
        if reverse_hit_ceiling:
            reasons.append(
                "price implies >150% sustained revenue growth — beyond any DCF's "
                "explanatory range"
            )

        return {
            "method": "s1_dcf",
            "dcf_base_per_share": base_price,
            "expected_price": expected_price,
            "upside_pct": upside_pct,
            "dcf_reliability": "high" if reliable else "low",
            "reliability_reason": "; ".join(reasons) or None,
            "scenarios": scenarios,
            "scenario_probabilities": {k: v["probability"] for k, v in scenarios.items()},
            "reverse_dcf_implied_growth": reverse_growth,
            "implied_growth_vs_base": (
                round(reverse_growth - inp["start_growth"], 4)
                if reverse_growth is not None else None
            ),
            "assumptions": {
                "revenue_latest_fy": inp["rev0"],
                "start_revenue_growth": round(inp["start_growth"], 4),
                "start_fcf_margin": round(inp["start_fcf_margin"], 4),
                "mature_fcf_margin": IPO_DCF_MATURE_FCF_MARGIN,
                "wacc": IPO_DCF_WACC,
                "terminal_growth": IPO_DCF_TERMINAL_GROWTH,
                "projection_years": IPO_DCF_YEARS,
                "net_debt": inp["net_debt"],
                "shares_outstanding": inp["shares"],
            },
        }
    except Exception as e:
        log.warning("compute_ipo_dcf failed: %s", e)
        return None
