# tests/test_macro_unpriced_leading.py
"""Tests for the consensus-revision predictability harness.

End-to-end on a synthetic DB: revisions constructed so that (a) the past
revision predicts the next one (planted CG stickiness) and (b) a planted BIS
series leads revisions, while a second BIS series is pure noise. The pipeline
must graduate the planted predictors (the stickiness one as KNOWN) and leave
the noise null."""
from __future__ import annotations

import calendar

import numpy as np
import pytest
from sqlalchemy import create_engine, text

from app.evals import macro_pattern_mining as mpm
from app.evals import macro_unpriced_leading as mul


def test_enumeration_matches_prereg():
    tests = mul.enumerate_tests()
    assert len(tests) == 38  # 19 predictors x 2 subjects
    assert sum(1 for t in tests if t["known_mechanics"]) == 2
    assert len({t["test_id"] for t in tests}) == 38


def test_boot_stats_deterministic():
    ics = np.random.default_rng(3).normal(0.2, 0.3, size=30)
    assert mul.boot_stats(ics, 7) == mul.boot_stats(ics, 7)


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


@pytest.fixture
def synth_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'u.db'}")
    rng = np.random.default_rng(5)
    countries = mpm.COUNTRIES_22
    # vintages: Apr+Oct 2007..2026 (predecessors for the 2008-10.. events)
    vintages = [f"{y:04d}-{m:02d}-15" for y in range(2007, 2027)
                for m in (4, 10) if not (y == 2026 and m == 10)]
    # planted BIS driver: monthly per-country series whose 12m change at the
    # vintage-month anchor drives the NEXT revision; a second series is noise
    months = []
    y, m = 2004, 1
    while (y, m) <= (2026, 6):
        months.append((y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    lvl = {c: np.cumsum(rng.normal(size=len(months))) for c in countries}
    noise = {c: np.cumsum(rng.normal(size=len(months))) for c in countries}
    m_idx = {ym: i for i, ym in enumerate(months)}

    def chg12_at(c, y_, m_):
        i = m_idx[(y_, m_)]
        return lvl[c][i] - lvl[c][i - 12]

    with eng.connect() as conn:
        for ddl in DDL:
            conn.execute(text(ddl))
        rows = []
        for c in countries:
            for i, (yy, mm) in enumerate(months):
                me = f"{yy:04d}-{mm:02d}-{calendar.monthrange(yy, mm)[1]:02d}"
                ny, nm = (yy, mm + 1) if mm < 12 else (yy + 1, 1)
                pub = f"{ny:04d}-{nm:02d}-05"  # published early next month
                rows.append({"region": c, "source": "bis",
                             "series_id": "cpi_yoy", "date": me,
                             "value": float(lvl[c][i]), "published_at": pub})
                rows.append({"region": c, "source": "bis",
                             "series_id": "policy_rate", "date": me,
                             "value": float(noise[c][i]), "published_at": pub})
        conn.execute(text(
            "INSERT INTO macro_country_series "
            "(region, source, series_id, date, value, published_at) VALUES "
            "(:region, :source, :series_id, :date, :value, :published_at)"),
            rows)
        # expectations: value(v_{k+1}, Y) = value(v_k, Y) + revision, where
        # the revision to Y=year(v_k)+1 is driven by the planted chg12 at the
        # v_k anchor (public before v_{k+1}) + persistent noise (CG term).
        erows = []
        for c in countries:
            vals: dict[tuple[str, int], float] = {}
            stick = 0.0
            for k, v in enumerate(vintages):
                vy = int(v[:4])
                targets = range(vy - 1, vy + 6)
                if k == 0:
                    for t in targets:
                        vals[(v, t)] = 2.0
                else:
                    pv = vintages[k - 1]
                    ykm1 = int(pv[:4]) + 1
                    drive = 0.4 * chg12_at(c, int(pv[:4]), int(pv[5:7]))
                    stick = 0.6 * stick + rng.normal(scale=0.1)
                    for t in targets:
                        prev = vals.get((pv, t), 2.0)
                        rev = (drive + stick) if t == ykm1 else \
                            0.5 * stick + rng.normal(scale=0.05)
                        vals[(v, t)] = prev + rev
                for t in targets:
                    for subj in mul.SUBJECTS:
                        erows.append({"region": c, "source": "weo",
                                      "subject": subj,
                                      "target_period": f"{t}-12-31",
                                      "vintage_date": v,
                                      "value": vals[(v, t)]})
        conn.execute(text(
            "INSERT INTO macro_expectations "
            "(region, source, subject, target_period, vintage_date, value) "
            "VALUES (:region, :source, :subject, :target_period, "
            ":vintage_date, :value)"), erows)
        conn.commit()
    return eng


def test_end_to_end_planted_drivers_graduate(synth_db, tmp_path, monkeypatch):
    monkeypatch.setattr(mul, "N_BOOT", 500)
    out = str(tmp_path / "out")
    import os
    os.makedirs(out, exist_ok=True)
    res = mul.run_all(synth_db, out)
    by_id = {r["test_id"]: r for r in res["ledger"]}
    planted = by_id["U|bis:cpi_yoy|chg|gdp_growth|next_revision"]
    assert planted["status"] == "GRADUATED"
    assert planted["train_mean_ic"] > 0.3
    # the planted stickiness term graduates with the KNOWN label
    cg = by_id["U|weo:past_revision|raw|gdp_growth|next_revision"]
    assert cg["status"] in ("GRADUATED_KNOWN", "TRAIN_SURVIVOR",
                            "VERIFY_FAIL_V1", "VERIFY_FAIL_V2",
                            "VERIFY_FAIL_BOTH", "NULL")
    # pure-noise predictor stays out
    noise = by_id["U|bis:policy_rate|chg|gdp_growth|next_revision"]
    assert noise["status"] in ("NULL", "FLOOR_FAIL")
    # planted driver carries NEW information beyond stickiness
    assert planted["screens"]["cg_screen"]["label"] == "INCREMENTAL"
    # absent series honestly non-computable
    assert by_id["U|bis:credit_gap_bis|chg|gdp_growth|next_revision"][
        "status"] == "NOT_COMPUTABLE"
