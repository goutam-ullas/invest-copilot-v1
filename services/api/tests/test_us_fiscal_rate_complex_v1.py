from copy import deepcopy

import pytest

from app.fund_policy.us_fiscal_rate_complex_v1 import AUTHORITY, build_result


def inputs():
    return {
        "schema_version": "1.0",
        "artifact": "us_fiscal_rate_complex_input_v1",
        "as_of_date": "2026-08-28",
        "owner_currency": "EUR",
        "treasury_snapshots": {
            "current": {"date": "2026-08-28", "nominal_2y_pct": 4.34, "nominal_10y_pct": 4.73, "nominal_30y_pct": 5.22, "real_10y_pct": 2.42},
            "prior_year": {"date": "2025-08-29", "nominal_2y_pct": 3.59, "nominal_10y_pct": 4.23, "nominal_30y_pct": 4.92, "real_10y_pct": 1.82},
        },
        "term_premium_snapshots": {
            "current": {"date": "2026-07-31", "acm_10y_fitted_yield_pct": 4.82, "acm_10y_term_premium_pct": 0.84},
            "prior_year": {"date": "2025-07-31", "acm_10y_fitted_yield_pct": 4.40, "acm_10y_term_premium_pct": 0.63},
        },
        "fiscal_outlook": {
            "deficit_gdp_2026_pct": 5.8,
            "debt_held_by_public_gdp_2026_pct": 101.0,
            "debt_held_by_public_gdp_2036_pct": 120.0,
            "net_interest_2026_usd_trillion": 1.0,
            "net_interest_2036_usd_trillion": 2.1,
        },
        "policy_intervention_thesis": {"article_date": "2026-08-24", "article_title": "x", "author": "x", "claims": []},
        "interpretation_boundary": {
            "acute_crisis_claimed": False,
            "fiscal_sustainability_problem_claimed": True,
            "nominal_minus_real_is_exact_breakeven_claimed": False,
            "term_premium_observed_claimed": False,
        },
        "sources": {},
        "authority": dict(AUTHORITY),
    }


def d6():
    scenarios = []
    for scenario_id in (
        "productivity_upside", "deflationary_credit_contraction",
        "stagflation_positive_stock_bond_correlation",
        "fiscal_dominance_currency_debasement", "liquidity_crisis",
    ):
        scenarios.append({
            "scenario_id": scenario_id,
            "cases": [
                {"case_id": "lower", "portfolio_return": -0.2},
                {"case_id": "point", "portfolio_return": -0.1},
                {"case_id": "upper", "portfolio_return": 0.1},
            ],
        })
    return {
        "artifact": "d6_base_scenario_robustness_result",
        "authority": dict(AUTHORITY),
        "points": [{"point_id": point, "scenario_results": deepcopy(scenarios)} for point in ("R08", "R10", "R12", "R14")],
    }


def test_builds_closed_current_state_result():
    result = build_result(inputs(), d6())
    assert result["status"] == "STRUCTURAL_FISCAL_PRESSURE_CONFIRMED_ACUTE_TREASURY_CRISIS_NOT_ESTABLISHED"
    assert result["yield_decomposition"]["year_over_year_changes"]["nominal_10y_bps"] == 50.0
    assert result["yield_decomposition"]["year_over_year_changes"]["real_10y_bps"] == 60.0
    assert result["yield_decomposition"]["year_over_year_changes"]["nominal_minus_real_10y_bps"] == -10.0
    assert result["acm_term_premium_decomposition"]["term_premium_change_bps"] == 21.0
    assert result["acm_term_premium_decomposition"]["expected_average_short_rate_change_bps"] == 21.0
    assert len(result["scenario_bridge"]) == 20
    assert all(value is False for value in result["authority"].values())


def test_rejects_open_authority():
    source = inputs()
    source["authority"]["allocation"] = True
    with pytest.raises(ValueError, match="authority"):
        build_result(source, d6())


def test_rejects_acute_crisis_assumption():
    source = inputs()
    source["interpretation_boundary"]["acute_crisis_claimed"] = True
    with pytest.raises(ValueError, match="boundary"):
        build_result(source, d6())


def test_rejects_d6_open_authority():
    source = d6()
    source["authority"]["trades"] = True
    with pytest.raises(ValueError, match="D6"):
        build_result(inputs(), source)
