# tests/test_macro_template_validation.py
"""Dalio-engine Phase 2: template-validation eval mechanics on synthetic panels."""
from __future__ import annotations

import numpy as np
import pytest

from app.evals import macro_template_validation as mtv


def _synthetic_panel(n_countries: int = 6, years: tuple[int, int] = (1900, 2000)) -> dict:
    """Engineered panel: credit booms precede crises; equities crash at crises."""
    rng = np.random.default_rng(7)
    panel: dict = {}
    y0, y1 = years
    for ci in range(n_countries):
        country = f"c{ci}"
        crisis_years = {y0 + 30 + ci, y0 + 70 + ci}
        loans, gdp, cpi, eq, lt, ca, flags = {}, {}, {}, {}, {}, {}, {}
        credit_level = 50.0
        gdp_level = 100.0
        cpi_level = 10.0
        for y in range(y0, y1 + 1):
            pre_crisis = any(0 < cy - y <= 3 for cy in crisis_years)
            post_crisis = any(0 <= y - cy <= 2 for cy in crisis_years)
            credit_level += (6.0 if pre_crisis else 0.5) + rng.normal(0, 0.3)
            if post_crisis:
                credit_level += 1.0  # denominator collapse keeps ratio rising
            gdp_growth = -0.04 if post_crisis else 0.035
            gdp_level *= 1.0 + gdp_growth + float(rng.normal(0, 0.003))
            cpi_level *= 1.02
            loans[y] = credit_level / 100.0 * gdp_level
            gdp[y] = gdp_level
            cpi[y] = cpi_level
            eq[y] = -0.25 if post_crisis else 0.08
            lt[y] = 5.0
            ca[y] = (-0.03 if pre_crisis else 0.0) * gdp_level
            flags[y] = 1.0 if y in crisis_years else 0.0
        panel[country] = {
            "total_loans_lcu": loans,
            "gdp_lcu": gdp,
            "cpi_index": cpi,
            "equity_total_return": eq,
            "long_rate_pct": lt,
            "current_account_lcu": ca,
            "crisis_flag": flags,
        }
    return mtv.derive_series(panel)


def test_auc_known_values():
    assert mtv.auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == 1.0
    assert mtv.auc([1, 0], [0.5, 0.5]) == 0.5
    assert mtv.auc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == 0.0
    assert mtv.auc([1, 1], [0.5, 0.6]) is None  # no negatives


def test_event_study_directions_on_synthetic():
    panel = _synthetic_panel()
    t1 = mtv.t1_event_study(panel, exclude_wars=False)
    assert t1["n_onsets"] == 12
    # credit runs up into crises faster than baseline
    assert t1["t1a_credit_runup"]["crisis_mean_d3_pp"] > t1["t1a_credit_runup"]["baseline_mean_d3_pp"]
    assert t1["t1a_credit_runup"]["p_two_sided"] < 0.05
    # equities do worse through crises
    assert t1["t1b_equity_bust"]["crisis_mean_real_3y_pct"] < t1["t1b_equity_bust"]["baseline_mean_real_3y_pct"]
    # output contracts and credit/GDP rises in the bust
    assert t1["t1c_output_decline_pct"] < -2.0
    assert t1["t1e_debt_gdp_change_in_bust_pp"] > 0


def test_ewi_auc_detects_engineered_boom(panel=None):
    panel = panel or _synthetic_panel()
    t2 = mtv.t2_ewi(panel, exclude_wars=False)
    res = t2["credit_d3"]
    assert res["n_positive"] > 0
    assert res["point"] > 0.75  # engineered boom -> clearly detectable
    assert res["ci95"][0] > 0.5


def test_hamilton_gap_annual_one_sided():
    series = {y: 100.0 + (y - 1900) * 1.0 for y in range(1900, 1961)}
    flat = mtv.hamilton_gap_annual(series, 1960)
    assert flat is not None and abs(flat) < 1.0
    series[1960] += 15.0
    bump = mtv.hamilton_gap_annual(series, 1960)
    assert bump is not None and bump > 10.0
    assert mtv.hamilton_gap_annual({1900: 1.0}, 1900) is None


def test_t5_scoring_math():
    proj = {f"c{i}": float(i) for i in range(10)}
    realized = {f"c{i}": float(i) + 0.5 for i in range(10)}
    out = mtv.t5_score_projections(proj, realized)
    assert out["scoreable"] is True
    assert out["mae_pp"] == pytest.approx(0.5)
    assert out["share_within_1pp"] == 1.0
    assert out["rank_corr"] == pytest.approx(1.0)
    assert mtv.t5_score_projections({"a": 1.0}, {"a": 2.0})["scoreable"] is False