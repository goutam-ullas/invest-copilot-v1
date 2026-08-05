# tests/test_macro_pattern_mining.py
"""Tests for the macro pattern-mining sweep harness.

Unit-level: transforms, Spearman ties, BH-FDR, bootstrap determinism, PIT
filtering. End-to-end: a synthetic DB with ONE planted cross-sectional signal
must graduate through train->verify while a pure-noise predictor stays null.
"""
from __future__ import annotations

import calendar

import numpy as np
import pytest
from sqlalchemy import create_engine, text

from app.evals import macro_pattern_mining as mpm


# ------------------------------------------------------------- unit: math
def test_spearman_monotone_and_ties():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    assert mpm.spearman(x, x * 2 + 1) == pytest.approx(1.0)
    assert mpm.spearman(x, -x) == pytest.approx(-1.0)
    # ties: [1,1,2] ranks avg -> [0.5, 0.5, 2]
    r = mpm.rank_avg(np.array([1.0, 1.0, 2.0]))
    assert list(r) == [0.5, 0.5, 2.0]
    # constant vector -> None
    assert mpm.spearman(np.array([1.0, 1.0]), np.array([1.0, 2.0])) is None


def test_transforms():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    chg = mpm.t_chg(x, 2)
    assert np.isnan(chg[0]) and np.isnan(chg[1])
    assert chg[2] == pytest.approx(2.0)
    acc = mpm.t_chg(mpm.t_chg(x, 2), 2)  # linear series -> zero acceleration
    assert acc[4] == pytest.approx(0.0)
    z = mpm.t_level_z(x, 3)
    assert np.isnan(z[0]) and np.isnan(z[1])
    # at i=2: mean(1,2,3)=2, sd=1 -> z=1
    assert z[2] == pytest.approx(1.0)
    p = mpm.t_pctile(x, 3)
    assert np.isnan(p[1]) and p[2] == pytest.approx(1.0)  # 3 is max of {1,2,3}
    assert p[5] == pytest.approx(1.0)
    lag = mpm.lag_cols(np.array([[1.0, 2.0, 3.0]]), 1)
    assert np.isnan(lag[0, 0]) and lag[0, 1] == 1.0


def test_bh_fdr():
    flags, thresh = mpm.bh_fdr([0.001, 0.2, 0.9], 0.05)
    assert flags == [True, False, False]
    assert thresh == pytest.approx(0.001)
    # all null
    flags, _ = mpm.bh_fdr([0.5, 0.6, 0.7], 0.05)
    assert flags == [False, False, False]
    # step-up: p2 pulls p1 in
    flags, _ = mpm.bh_fdr([0.02, 0.033], 0.05)
    assert flags == [True, True]


def test_bootstrap_deterministic_and_power():
    rng = np.random.default_rng(7)
    planted = rng.normal(0.3, 0.2, size=200)
    null = rng.normal(0.0, 0.2, size=200)
    a = mpm.boot_stats(planted, 6, seed_key=42)
    b = mpm.boot_stats(planted, 6, seed_key=42)
    assert a == b  # deterministic
    assert a["p_two"] <= 1.0 / mpm.N_BOOT * 2 + 1e-12
    assert mpm.boot_stats(null, 6, seed_key=43)["p_two"] > 0.05


def test_ic_series_planted():
    rng = np.random.default_rng(11)
    P = rng.normal(size=(12, 300))
    O = 0.8 * P + 0.2 * rng.normal(size=(12, 300))
    ics = mpm.ic_series(P, O, list(range(12)), np.arange(300), 6)
    assert len(ics) == 300
    assert ics.mean() > 0.7
    On = rng.normal(size=(12, 300))
    icn = mpm.ic_series(P, On, list(range(12)), np.arange(300), 6)
    assert abs(icn.mean()) < 0.05


def test_enumeration_count_matches_prereg():
    tests = mpm.enumerate_tests()
    assert len(tests) == 576  # the declared multiplicity denominator
    assert sum(1 for t in tests if t["klass"] == "B") == 188
    assert sum(1 for t in tests if t["klass"] == "C") == 188
    assert sum(1 for t in tests if t["klass"] == "D") == 200
    assert len({t["test_id"] for t in tests}) == 576
    self_ar = [t for t in tests if t["self_ar"]]
    # cpi_yoy->d_cpi and policy_rate->d_policy across 5 transforms x 2 lags
    assert len(self_ar) == 20


# ------------------------------------------------------- synthetic database
DDL = [
    """CREATE TABLE macro_country_series (
        region TEXT, source TEXT, series_id TEXT, date TEXT,
        value REAL, published_at TEXT)""",
    """CREATE TABLE macro_reference_series (
        dataset TEXT, country TEXT, series_id TEXT, date TEXT, value REAL)""",
    """CREATE TABLE macro_expectations (
        region TEXT, source TEXT, subject TEXT, target_period TEXT,
        vintage_date TEXT, value REAL)""",
    """CREATE TABLE market_price_daily (symbol TEXT, ts TEXT, close_tr REAL)""",
]


def _month_ends(y0, m0, y1, m1):
    out = []
    y, m = y0, m0
    while (y, m) <= (y1, m1):
        out.append((y, m, f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


@pytest.fixture
def planted_db(tmp_path):
    """22 countries, 1994-2025. bis:cpi_yoy is a planted cross-sectional
    signal: next-month ETF return is driven by the country's cpi value from
    two months back (which is exactly the PIT-available value at the anchor,
    given the +14d publication lag). bis:policy_rate is pure noise."""
    eng = create_engine(f"sqlite:///{tmp_path/'m.db'}")
    rng = np.random.default_rng(99)
    months = _month_ends(1994, 1, 2025, 12)
    n = len(months)
    countries = mpm.COUNTRIES_22
    sig = {c: rng.normal(size=n) for c in countries}
    noise = {c: rng.normal(size=n) for c in countries}
    with eng.connect() as conn:
        for ddl in DDL:
            conn.execute(text(ddl))
        rows = []
        for c in countries:
            for i, (y, m, me) in enumerate(months):
                pub = f"{y:04d}-{m:02d}-14"  # published ~14d into NEXT month
                ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
                pub = f"{ny:04d}-{nm:02d}-14"
                rows.append({"region": c, "source": "bis",
                             "series_id": "cpi_yoy", "date": me,
                             "value": float(sig[c][i]), "published_at": pub})
                rows.append({"region": c, "source": "bis",
                             "series_id": "policy_rate", "date": me,
                             "value": float(noise[c][i]), "published_at": pub})
        conn.execute(text(
            "INSERT INTO macro_country_series "
            "(region, source, series_id, date, value, published_at) VALUES "
            "(:region, :source, :series_id, :date, :value, :published_at)"),
            rows)
        etf_by_country = {v: k for k, v in mpm.ETF_COUNTRY.items()}
        prows = []
        for c in countries:
            price = 100.0
            for i, (y, m, me) in enumerate(months):
                # return during month i driven by sig from month i-2 (the
                # PIT-visible value at the prior month-end anchor)
                drive = sig[c][i - 2] if i >= 2 else 0.0
                r = max(-0.5, 0.05 * drive + 0.005 * float(rng.normal()))
                price *= (1.0 + r)
                prows.append({"symbol": etf_by_country[c], "ts": me,
                              "close_tr": price})
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, ts, close_tr) "
            "VALUES (:symbol, :ts, :close_tr)"), prows)
        conn.commit()
    return eng


def test_pit_filter_excludes_unpublished(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'p.db'}")
    with eng.connect() as conn:
        for ddl in DDL:
            conn.execute(text(ddl))
        conn.execute(text(
            "INSERT INTO macro_country_series VALUES "
            "('us','bis','cpi_yoy','2000-01-31',5.0,'2000-03-15')"))
        conn.commit()
    pit = mpm.load_monthly_pit(eng, mpm.COUNTRIES_C)
    grid = pit[("bis", "cpi_yoy")]
    us = mpm.COUNTRIES_C.index("us")
    jan, feb, mar = (mpm.A_IDX["2000-01-31"], mpm.A_IDX["2000-02-29"],
                     mpm.A_IDX["2000-03-31"])
    assert np.isnan(grid[us, jan]) and np.isnan(grid[us, feb])
    assert grid[us, mar] == 5.0  # visible only once published


def test_end_to_end_planted_signal_graduates(planted_db, tmp_path, monkeypatch):
    monkeypatch.setattr(mpm, "N_BOOT", 500)  # speed; still deterministic
    out = str(tmp_path / "out")
    import os
    os.makedirs(out, exist_ok=True)
    data = mpm.MiningData(planted_db)
    ledger = mpm.stage_train(data, out)
    assert len(ledger) == 576
    by_id = {r["test_id"]: r for r in ledger}
    planted = by_id["B|bis:cpi_yoy|xz|l0|cs_etf_ret|h1"]
    assert planted["status"] == "TRAIN_SURVIVOR"
    assert planted["train_mean_ic"] > 0.5
    noise = by_id["B|bis:policy_rate|xz|l0|cs_etf_ret|h1"]
    assert noise["status"] in ("NULL", "FLOOR_FAIL")
    # absent series are honestly non-computable, not silently null
    assert by_id["B|bis:credit_gap_bis|xz|l0|cs_etf_ret|h1"]["status"] == \
        "NOT_COMPUTABLE"
    ck = mpm.stage_verify(data, out)
    by_id = {r["test_id"]: r for r in ck["ledger"]}
    assert by_id["B|bis:cpi_yoy|xz|l0|cs_etf_ret|h1"]["status"] == "GRADUATED"
    # planted signal is cross-sectional: verify passed on BOTH halves
    assert by_id["B|bis:cpi_yoy|xz|l0|cs_etf_ret|h1"]["v2"]["p_one"] <= 0.05
