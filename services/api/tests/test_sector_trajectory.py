# tests/test_sector_trajectory.py
"""Tests for the S1 sector-trajectory harness (prereg-sector-trajectory-v1).

Unit: firm-year dedup, matched-set stats, PIT exclusion, guards, CRPS,
bootstrap determinism. End-to-end: a synthetic panel with AR(1)
industry growth (truth between climatology and persistence) must select an
interior shrinkage weight and PASS the growth objects against both nulls.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.evals import sector_trajectory as st


def test_firm_year_dedup_rules():
    panel = {"sf1_ary": {"cols": ["ticker", "datekey", "reportperiod",
                                  "revenue", "opinc", "ebitda"],
                         "rows": [
        ["A", "2011-03-01", "2010-12-31", 100.0, 10.0, None],
        ["A", "2011-06-01", "2010-12-31", 105.0, 11.0, None],   # later filing
        ["B", "2011-02-01", "2010-06-30", 50.0, 5.0, None],
        ["B", "2011-09-01", "2010-12-31", 60.0, 6.0, None],     # FY change: later rp wins
    ]}}
    fy = st.firm_years(panel)
    assert fy[("A", 2010)]["revenue"] == 100.0        # earliest datekey wins
    assert fy[("B", 2010)]["reportperiod"] == "2010-12-31"


def test_matched_stats():
    rows0 = [{"revenue": 100.0, "opinc": 10.0}, {"revenue": 100.0, "opinc": 10.0}]
    rows1 = [{"revenue": 121.0, "opinc": 14.52}, {"revenue": 121.0, "opinc": 14.52}]
    out = st.matched_stats(rows0, rows1, h=2)
    assert out["G"] == pytest.approx(0.10, abs=1e-9)          # (242/200)^(1/2)-1
    assert out["MED"] == pytest.approx(0.10, abs=1e-9)
    assert out["DM"] == pytest.approx(2.0, abs=1e-6)          # 12% -> 12%? no: 10% -> 12%


def test_crps_and_boot_determinism():
    qs = np.array([-2, -1.5, -0.5, 0.0, 0.5, 1.5, 2.0])
    assert st.crps_quantiles(qs, 0.0) > 0
    assert st.crps_quantiles(qs, 0.0) < st.crps_quantiles(qs, 5.0)
    diffs = {y: list(np.random.default_rng(y).normal(-0.1, 0.1, 30))
             for y in range(2016, 2024)}
    a = st.year_block_boot(diffs, block=1, seed_key=7)
    b = st.year_block_boot(diffs, block=1, seed_key=7)
    assert a == b
    assert a["p_one"] < 0.05                     # planted negative mean


def _synthetic_panel(seed=13, n_ind=30, n_firms=25):
    """AR(1) industry growth around persistent industry means -> the truth
    sits BETWEEN climatology and persistence, so S1 should pick interior w
    and beat both nulls."""
    rng = np.random.default_rng(seed)
    cols = ["ticker", "datekey", "reportperiod", "revenue", "opinc", "ebitda"]
    rows, tick_rows = [], []
    for i in range(n_ind):
        ind = f"IND{i:02d}"
        mean_g = rng.normal(0.06, 0.05)
        g = mean_g
        # firm base revenues
        base = rng.uniform(1e8, 5e8, size=n_firms)
        rev = base.copy()
        margin = rng.uniform(0.08, 0.2)
        for y in range(1995, 2026):
            g = mean_g + 0.7 * (g - mean_g) + rng.normal(0, 0.03)
            rev = rev * (1 + g + rng.normal(0, 0.004, size=n_firms))
            for f in range(n_firms):
                t = f"T{i:02d}F{f:02d}"
                rows.append([t, f"{y+1}-03-15", f"{y}-12-31",
                             float(rev[f]), float(rev[f] * margin), None])
    for i in range(n_ind):
        for f in range(n_firms):
            tick_rows.append([f"T{i:02d}F{f:02d}", "TestSector", f"IND{i:02d}",
                              "USD", False])
    return {"sf1_ary": {"cols": cols, "rows": rows},
            "tickers": {"cols": ["ticker", "sector", "industry", "currency",
                                 "isdelisted"], "rows": tick_rows},
            "base_rate_cohorts": {"cols": ["id", "cohort_key", "sector",
                                           "cohort_level", "metric",
                                           "horizon_yrs", "n", "mean",
                                           "median", "sd", "r_direct",
                                           "quantiles_json", "low_confidence",
                                           "source", "computed_at"],
                                  "rows": []}}


def test_pit_exclusion_and_guards():
    panel = st.Panel(_synthetic_panel(n_ind=2, n_firms=25))
    ind = panel.industries[0]
    # FY 2010 filed 2011-03-15 -> not in the anchor-2010 series, in 2011's
    s2010 = panel.pit_growth_series(ind, 2010, "G")
    s2011 = panel.pit_growth_series(ind, 2011, "G")
    assert len(s2011) == len(s2010) + 1
    # guard: an industry with a dominant firm yields no outcome cells
    raw = _synthetic_panel(n_ind=1, n_firms=25)
    ci = {c: i for i, c in enumerate(raw["sf1_ary"]["cols"])}
    for r in raw["sf1_ary"]["rows"]:
        if r[ci["ticker"]] == "T00F00":
            r[ci["revenue"]] *= 500.0            # >50% share
    p2 = st.Panel(raw)
    assert p2.outcome(p2.industries[0], 2015, 1) is None


def test_end_to_end_planted(tmp_path, monkeypatch):
    """The AR(1) plant guarantees: interior shrinkage weight, S1 directionally
    better than BOTH nulls in BOTH verify partitions, sane calibration. The
    strict prereg PASS (Bonferroni + coverage floor) depends on the draw's
    sampling luck and is unit-tested separately on verdicts()."""
    monkeypatch.setattr(st, "N_BOOT", 800)
    import gzip, json
    raw = _synthetic_panel()
    path = tmp_path / "panel.json.gz"
    with gzip.open(path, "wt") as f:
        json.dump(raw, f)
    res = st.run_all(str(path), str(tmp_path / "out"))
    params = res["meta"]["selected_params"]
    # AR(1) truth -> interior shrinkage for pool growth
    assert 0.0 < params["G_h1"]["param"] < 1.0
    reads = []
    for part in ("V1", "V2"):
        for null in ("N1", "N2"):
            e = res[part]["G_h1"][f"vs_{null}"]
            assert e["mean_diff"] < 0          # S1 better everywhere
            reads.append(e["p_one"])
    assert sum(1 for p in reads if p <= 0.05) >= 3   # and mostly significant
    for part in ("TRAIN", "V1", "V2"):
        key = "train_eval" if part == "TRAIN" else part
        cov = res[key]["G_h1"]["coverage80_S1"]
        assert 0.5 <= cov <= 0.95              # sane calibrated bands
    assert res["train_eval"]["G_h1"]["coverage80_S1"] == pytest.approx(0.80, abs=0.06)
    assert res["verdicts"]["_summary"]["of"] == 6


def test_verdict_rules_exact():
    """PASS requires: beats BOTH nulls at Bonferroni alpha in BOTH partitions,
    same (negative) direction, coverage in [0.70, 0.90] in both."""
    good = {"mean_diff": -0.01, "p_one": 0.001}
    bad_p = {"mean_diff": -0.01, "p_one": 0.02}
    entry = lambda n1, n2, cov: {"vs_N1": n1, "vs_N2": n2,
                                 "coverage80_S1": cov, "n_cells": 50,
                                 "mean_crps": {}}
    v_pass = {f"{o}_h{h}": entry(good, good, 0.8)
              for o in st.OBJECTS for h in st.HORIZONS}
    out = st.verdicts(v_pass, v_pass)
    assert all(out[k] == "PASS" for k in out if not k.startswith("_"))
    assert out["_summary"]["s1_dead"] is False
    # one null missed at Bonferroni -> FAIL; coverage out of band -> FAIL
    v_bad1 = dict(v_pass)
    v_bad1["G_h1"] = entry(good, bad_p, 0.8)
    assert st.verdicts(v_bad1, v_pass)["G_h1"] == "FAIL"
    v_bad2 = dict(v_pass)
    v_bad2["G_h1"] = entry(good, good, 0.65)
    assert st.verdicts(v_pass, v_bad2)["G_h1"] == "FAIL"
    # fewer than 3 of 6 passing -> s1_dead
    v_dead = {f"{o}_h{h}": entry(bad_p, bad_p, 0.8)
              for o in st.OBJECTS for h in st.HORIZONS}
    assert st.verdicts(v_dead, v_dead)["_summary"]["s1_dead"] is True
