# tests/test_macro_surprises.py
"""Phase 5.2: surprise objects on the vintage-PIT expectations panel."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import macro_surprises as ms


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


def _seed_vintage(conn, region, subject, vintage, path):
    conn.execute(
        text(
            "INSERT INTO macro_expectations (region, source, subject, target_period, vintage_date, value) "
            "VALUES (:r, 'imf_weo', :s, :tp, :v, :val)"
        ),
        [{"r": region, "s": subject, "tp": f"{y}-12-31", "v": vintage, "val": val} for y, val in path.items()],
    )


def test_expectation_revision(db_engine):
    with db_engine.connect() as conn:
        _seed_vintage(conn, "us", "gdp_growth", "2024-10-15", {2025: 2.2, 2026: 2.0})
        _seed_vintage(conn, "us", "gdp_growth", "2025-04-15", {2025: 1.8, 2026: 1.7})
        conn.commit()
        rev = ms.expectation_revision(conn, "us", "gdp_growth", "2025-06-01")
    assert rev["vintage"] == "2025-04-15" and rev["prev_vintage"] == "2024-10-15"
    assert rev["revisions_pp"][2025] == pytest.approx(-0.4)
    assert rev["next_year_revision_pp"] == pytest.approx(-0.3)
    # only one vintage -> None
    with db_engine.connect() as conn:
        assert ms.expectation_revision(conn, "us", "gdp_growth", "2024-11-01") is None


def test_state_surprise_uses_pre_year_vintage(db_engine):
    with db_engine.connect() as conn:
        _seed_vintage(conn, "gb", "cpi_inflation", "2023-10-15", {2024: 2.0})
        _seed_vintage(conn, "gb", "cpi_inflation", "2024-04-15", {2024: 3.5})  # mid-year; must NOT be used
        conn.execute(
            text(
                "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
                "VALUES ('gb','bis','cpi_yoy',:d,:v,:d)"
            ),
            [{"d": f"2024-{m:02d}-01", "v": 3.0} for m in range(1, 13)],
        )
        conn.commit()
        s = ms.state_surprise(conn, "gb", "cpi_inflation", 2024)
    assert s["vintage"] == "2023-10-15"
    assert s["discounted"] == 2.0 and s["realized"] == pytest.approx(3.0)
    assert s["surprise_pp"] == pytest.approx(1.0)


def test_calibrated_band_covers_declared_share():
    panel = [{"surprise_pp": float(x)} for x in range(-20, 21)]  # uniform -20..20
    band = ms.calibrated_band(panel, 0.8)
    assert band["n"] == 41
    inside = sum(1 for p in panel if band["band_lo_pp"] <= p["surprise_pp"] <= band["band_hi_pp"])
    assert inside / band["n"] == pytest.approx(0.8, abs=0.05)
    assert ms.calibrated_band(panel[:10], 0.8) is None  # below min n


def test_engine_vs_consensus(db_engine):
    with db_engine.connect() as conn:
        _seed_vintage(conn, "us", "cpi_inflation", "2025-04-15", {2025: 3.0})
        conn.execute(
            text(
                "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
                "VALUES ('us','bis','cpi_yoy','2025-05-01',2.4,'2025-05-14')"
            )
        )
        conn.commit()
        out = ms.engine_vs_consensus(conn, "us", "2025-06-30")
    assert out["cpi_inflation"]["variant_pp"] == pytest.approx(-0.6)