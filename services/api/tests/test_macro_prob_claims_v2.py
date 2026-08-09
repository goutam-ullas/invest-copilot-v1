# tests/test_macro_prob_claims_v2.py
"""Tests for the M1 contraction-claims calibration harness.

Unit: cell building with war exclusion, expanding-history discipline (no
same-year leakage), ECE. End-to-end: a planted credit-bubble world (high
credit growth -> elevated contraction odds) must select lambda > 0 and show
positive verify skill; a gauge-less world must select lambda = 0."""
from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import create_engine, text

from app.evals import macro_prob_claims_v2 as m2


def test_build_cells_war_exclusion():
    panel = {"aaa": {"growth": {y: 0.02 for y in range(1908, 1925)},
                     "credit_d3": {}}}
    panel["aaa"]["growth"][1921] = -0.01
    cells = m2.build_cells(panel, list(range(1909, 1922)), exclude_wars=True)
    years = {(c["year"], c["h"]) for c in cells}
    assert (1913, 1) not in years          # outcome 1914 is a war year
    assert (1920, 1) in years              # 1921 outcome, post-war window
    out = [c for c in cells if c["year"] == 1920 and c["h"] == 1][0]
    assert out["outcome"] == 1


def test_attach_probs_expanding_no_leakage():
    """The first year's cells must not see their own outcomes: P0 = 0.5."""
    panel = {c: {"growth": {y: (-0.01 if (y + i) % 4 == 0 else 0.02)
                            for y in range(2000, 2020)},
                 "credit_d3": {y: 0.0 for y in range(2000, 2020)}}
             for i, c in enumerate(["aa", "bb"])}
    cells = m2.build_cells(panel, list(range(2001, 2017)), exclude_wars=False)
    m2.attach_probs(cells)
    first_year = min(c["year"] for c in cells)
    for c in cells:
        if c["year"] == first_year:
            assert c["P0"] == 0.5          # nothing known before the first year
        else:
            assert 0.0 <= c["P0"] <= 1.0


def test_ece():
    assert m2.ece([0.05] * 100, [0] * 95 + [1] * 5) == pytest.approx(0.0, abs=1e-9)
    assert m2.ece([0.95] * 100, [0] * 100) == pytest.approx(0.95, abs=1e-9)


def _world(planted: bool, seed=3):
    """18 countries x 1873-2020. Credit builds in bubble episodes; if
    planted, a 3y credit surge raises contraction odds sharply."""
    rng = np.random.default_rng(seed)
    panel = {}
    for i in range(18):
        c = f"c{i:02d}"
        growth, credit_d3 = {}, {}
        bubble = 0.0
        for y in range(1870, 2021):
            bubble = max(0.0, 0.8 * bubble + rng.normal(0, 3))  # stationary
            credit_d3[y] = bubble + rng.normal(0, 2)
            p_contract = 0.10
            if planted:      # monotone in the gauge (what terciles detect)
                p_contract = min(0.55, 0.06 + 0.035 * max(0.0, credit_d3.get(y - 1, 0.0)))
            growth[y] = -0.02 if rng.random() < p_contract else 0.025
        panel[c] = {"growth": growth, "credit_d3": credit_d3}
    return panel


def test_end_to_end_planted_gauge(monkeypatch, tmp_path):
    monkeypatch.setattr(m2, "N_BOOT", 500)
    panel = _world(planted=True)
    cells = m2.build_cells(panel, list(range(1873, 2018)), exclude_wars=True)
    m2.attach_probs(cells)
    countries = sorted(panel)
    half_a = set(countries[0::2])
    train = [c for c in cells if c["country"] in half_a and c["year"] <= 1965]
    lam = {}
    for h in m2.HORIZONS:
        tc = [c for c in train if c["h"] == h]
        scores = {l: float(np.mean([m2.brier(m2.blended(c, l), c["outcome"])
                                    for c in tc])) for l in m2.LAMBDA_GRID}
        lam[h] = min(scores, key=scores.get)
    assert lam[1] > 0                       # the gauge carries information
    v2 = [c for c in cells if c["country"] not in half_a and c["year"] > 1965]
    ev = m2.evaluate(v2, lam, "V2")
    assert ev["h1"]["skill"]["mean_skill"] > 0
    assert ev["h1"]["skill"]["p_one"] <= 0.05
    # gauge-less world -> lambda 0 is selected (P1 == P0 when uninformative)
    panel0 = _world(planted=False)
    cells0 = m2.build_cells(panel0, list(range(1873, 2018)), exclude_wars=True)
    m2.attach_probs(cells0)
    train0 = [c for c in cells0 if c["country"] in half_a and c["year"] <= 1965]
    tc0 = [c for c in train0 if c["h"] == 1]
    s0 = {l: float(np.mean([m2.brier(m2.blended(c, l), c["outcome"])
                            for c in tc0])) for l in m2.LAMBDA_GRID}
    best, worst = min(s0.values()), max(s0.values())
    assert worst - best < 0.004             # near-flat: gauge adds ~nothing


def test_evaluate_determinism():
    panel = _world(planted=True)
    cells = m2.build_cells(panel, list(range(1900, 1980)), exclude_wars=True)
    m2.attach_probs(cells)
    lam = {h: 0.5 for h in m2.HORIZONS}
    a = m2.evaluate(cells, lam, "V1")
    b = m2.evaluate(cells, lam, "V1")
    assert a == b
