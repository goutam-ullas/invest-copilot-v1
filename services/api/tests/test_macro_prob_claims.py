# tests/test_macro_prob_claims.py
"""Phase 5.3: CRPS-scored probability claims (fixtures, no network)."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import macro_prob_claims as mpc
from app.engines import macro_cycle_state as mcs


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(mpc, "get_engine", lambda: eng)
    monkeypatch.setattr(mcs, "get_engine", lambda: eng)
    monkeypatch.setattr(mcs, "_utc_today", lambda: date(2026, 8, 5))
    return eng


def test_crps_math():
    q = {0.05: -1.0, 0.10: -0.5, 0.25: 0.0, 0.50: 1.0, 0.75: 2.0, 0.90: 2.5, 0.95: 3.0}
    at_median = mpc.crps_from_quantiles(q, 1.0)
    far = mpc.crps_from_quantiles(q, 10.0)
    assert far > at_median > 0
    # symmetric quantiles, realized at center -> small; shifted -> larger
    sym = {0.05: -2, 0.10: -1, 0.25: -0.5, 0.50: 0, 0.75: 0.5, 0.90: 1, 0.95: 2}
    assert mpc.crps_from_quantiles(sym, 0.0) < mpc.crps_from_quantiles(sym, 3.0)


def _seed_expectations_and_seal(conn, region, vintage, next_year_vals, years_hist=18):
    """Vintages + realized spine + the expectations seal for one region."""
    from app.engines.macro_sources.bis_client import _write_ingest_seal

    rows = []
    # history of vintages so the surprise panel populates: pre-year vintage for
    # each historical year, plus spine cpi realized values
    for y in range(2026 - years_hist, 2026):
        rows.append({"r": region, "sub": "cpi_inflation", "tp": f"{y}-12-31",
                     "v": f"{y - 1}-10-15", "val": 2.0})
    for ty, val in next_year_vals.items():
        rows.append({"r": region, "sub": "cpi_inflation", "tp": f"{ty}-12-31", "v": vintage, "val": val})
    conn.execute(
        text(
            "INSERT INTO macro_expectations (region, source, subject, target_period, vintage_date, value) "
            "VALUES (:r, 'imf_weo', :sub, :tp, :v, :val)"
        ),
        rows,
    )
    cpi_rows = []
    for y in range(2026 - years_hist, 2026):
        for m in range(1, 13):
            cpi_rows.append({"d": f"{y}-{m:02d}-01", "v": 2.0 + (1.0 if y % 3 == 0 else -0.5)})
    conn.execute(
        text(
            "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
            f"VALUES ('{region}','bis','cpi_yoy',:d,:v,:d)"
        ),
        cpi_rows,
    )
    sealed = [
        dict(row) for row in conn.execute(
            text(
                "SELECT region, 'imf_weo' AS source, subject AS series_id, target_period AS date, "
                "value, vintage_date AS published_at, 'dbnomics:IMF/WEO' AS source_ref "
                "FROM macro_expectations WHERE source='imf_weo' "
                "ORDER BY region, subject, target_period, vintage_date"
            )
        ).mappings().all()
    ]
    _write_ingest_seal(conn, "expectations", covered_regions=[region], rows=sealed, asof_date="2026-08-01")


def test_seal_requires_expectations_seal(db_engine, monkeypatch):
    monkeypatch.setattr(mpc, "SUBJECT_REGIONS", {"cpi_inflation": ("gb",)})
    r = mpc.seal_claims(as_of="2026-08-01")
    assert r["ok"] is True and r["sealed"] == 0  # nothing sealed without the seal


def test_seal_settle_roundtrip(db_engine, monkeypatch):
    monkeypatch.setattr(mpc, "SUBJECT_REGIONS", {"cpi_inflation": ("gb",)})
    monkeypatch.setattr(mpc, "MIN_PANEL_N", 10)
    with db_engine.connect() as conn:
        _seed_expectations_and_seal(conn, "gb", "2026-04-15", {2027: 2.5, 2026: 2.4})
        conn.commit()

    r = mpc.seal_claims(as_of="2026-08-01")
    assert r["ok"] is True and r["sealed"] == 1 and r["target_year"] == 2027

    # write-once: sealing the same month again adds nothing
    r2 = mpc.seal_claims(as_of="2026-08-01")
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM macro_prob_claims")).scalar()
    assert n == 1

    with db_engine.connect() as conn:
        claim = conn.execute(
            text("SELECT center, band80_lo, band80_hi, status FROM macro_prob_claims")
        ).first()
    assert claim[0] == 2.5 and claim[1] < claim[0] < claim[2] and claim[3] == "open"

    # not yet resolvable (target 2027 in the future)
    s = mpc.settle_claims()
    assert s["ok"] is True and s["resolved"] == 0 and s["waiting"] == 1

    # force a resolvable claim: retarget it to a completed year with realized data
    with db_engine.connect() as conn:
        conn.execute(text("UPDATE macro_prob_claims SET target_period='2024-12-31'"))
        conn.commit()
    s2 = mpc.settle_claims()
    assert s2["resolved"] == 1
    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, realized, crps, crps_climatology, coverage_hit_80 FROM macro_prob_claims")
        ).first()
    assert row[0] == "resolved" and row[1] is not None and row[2] > 0
    assert row[3] is not None and row[4] in (0, 1)

    st = mpc.status()
    assert st["cpi_inflation"]["resolved"] == 1
    assert st["cpi_inflation"]["readout_eligible"] is False


def test_historical_anchor_rejected(db_engine):
    r = mpc.seal_claims(as_of="2020-01-01")
    assert r["ok"] is False and "current anchors" in r["error"]