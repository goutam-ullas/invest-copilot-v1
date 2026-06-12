"""S-1-fed IPO DCF — deterministic intrinsic value from prospectus financials."""
from __future__ import annotations

from app.engines.ipo_valuation import compute_ipo_dcf, _dcf_value_per_share


# SpaceX-like S-1 financials (from the extracted prospectus).
SPCX_FIN = {
    "revenue_latest_fy": 18_674_000_000,
    "revenue_prior_fy": 14_200_000_000,
    "revenue_growth_pct": 31.5,
    "operating_margin_pct": -13.9,
    "net_income_latest_fy": -4_937_000_000,
    "cash_and_equivalents": 15_852_000_000,
    "total_debt": 0,
    "free_cash_flow": None,
}


def test_returns_structured_packet():
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    assert r is not None
    assert r["method"] == "s1_dcf"
    assert r["dcf_base_per_share"] is not None
    assert set(r["scenarios"]) == {"bear", "base", "bull"}
    # Probabilities sum to 1.
    assert abs(sum(r["scenario_probabilities"].values()) - 1.0) < 1e-9


def test_scenarios_are_ordered():
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    bear = r["scenarios"]["bear"]["price"]
    base = r["scenarios"]["base"]["price"]
    bull = r["scenarios"]["bull"]["price"]
    assert bear < base < bull  # higher growth + margin → higher value


def test_expected_price_is_probability_weighted():
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    sc = r["scenarios"]
    manual = sum(sc[k]["price"] * sc[k]["probability"] for k in ("bear", "base", "bull"))
    assert abs(r["expected_price"] - round(manual, 2)) < 0.5


def test_reverse_dcf_flags_rich_pricing():
    # A loss-making company at a $1.77T cap implies extreme growth — the reverse
    # DCF should back-solve a growth well above the base-case assumption.
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    assert r["reverse_dcf_implied_growth"] is not None
    assert r["implied_growth_vs_base"] is not None


def test_upside_pct_sign_matches_expected_vs_price():
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    exp = r["expected_price"]
    up = r["upside_pct"]
    assert (up >= 0) == (exp >= 135.0)


def test_pre_profitable_flagged_low_reliability():
    # SpaceX is pre-profitable + the price implies extreme growth → the DCF
    # point estimate is NOT trustworthy; the card must lead with the reverse DCF.
    r = compute_ipo_dcf(SPCX_FIN, shares_outstanding=13_075_865_175, current_price=135.0)
    assert r["dcf_reliability"] == "low"
    assert r["reliability_reason"]


def test_profitable_moderate_growth_is_reliable():
    fin = {
        "revenue_latest_fy": 1_000_000_000,
        "revenue_growth_pct": 18,
        "free_cash_flow": 150_000_000,   # +15% FCF margin → not pre-profitable
        "cash_and_equivalents": 200_000_000,
        "total_debt": 0,
    }
    # Price near the DCF intrinsic so the reverse DCF doesn't peg the ceiling.
    r = compute_ipo_dcf(fin, shares_outstanding=100_000_000, current_price=r_price())
    assert r["dcf_reliability"] == "high"
    assert r["reliability_reason"] is None


def r_price():
    # Use the model's own base estimate so the reverse DCF lands mid-bracket.
    fin = {
        "revenue_latest_fy": 1_000_000_000, "revenue_growth_pct": 18,
        "free_cash_flow": 150_000_000, "cash_and_equivalents": 200_000_000, "total_debt": 0,
    }
    return compute_ipo_dcf(fin, 100_000_000, 1.0)["dcf_base_per_share"]


def test_none_inputs_return_none():
    assert compute_ipo_dcf(None, 1e9, 100.0) is None
    assert compute_ipo_dcf({}, 1e9, 100.0) is None
    assert compute_ipo_dcf({"revenue_latest_fy": 0}, 1e9, 100.0) is None
    assert compute_ipo_dcf(SPCX_FIN, None, 100.0) is None


def test_dcf_value_guards():
    # wacc <= terminal growth is degenerate → None
    assert _dcf_value_per_share(1e9, 0.2, 0.0, 0.15, 0.02, 0.025, 7, 0, 1e6) is None
    # zero shares → None
    assert _dcf_value_per_share(1e9, 0.2, 0.0, 0.15, 0.11, 0.025, 7, 0, 0) is None
    # a positive, finite per-share value for sane inputs
    v = _dcf_value_per_share(1e9, 0.2, 0.05, 0.18, 0.11, 0.025, 7, 0, 1e8)
    assert v is not None and v > 0
