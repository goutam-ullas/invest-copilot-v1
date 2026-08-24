"""Tests for the deep-history ingestion.

The failure this guards against is the quiet one: a source file that moves
or changes shape, parsed cleanly into nothing, reported as a success. That
pattern has burned this codebase before, so an empty parse is an error here
and the test asserts it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.century import jst_ingest
from app.migrations.runner import run_migrations


def _write_csv(path, rows: list[str]) -> str:
    target = path / "jst.csv"
    target.write_text("iso,year,eq_tr,bond_tr,bill_rate,cpi\n" + "\n".join(rows) + "\n")
    return str(target)


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'ingest.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(jst_ingest, "get_engine", lambda: eng)
    return eng


def test_missing_source_is_named_not_swallowed(db_engine, tmp_path):
    result = jst_ingest.run_ingest(csv_path=str(tmp_path / "absent.csv"))
    assert result["ok"] is False
    assert result["error"] == "source_not_found"


def test_a_clean_read_that_parses_nothing_is_a_failure(db_engine, tmp_path):
    """Header-only, or a file whose columns moved: not an empty success."""
    path = tmp_path / "empty.csv"
    path.write_text("iso,year,eq_tr,bond_tr,bill_rate,cpi\n")
    result = jst_ingest.run_ingest(csv_path=str(path))
    assert result["ok"] is False
    assert result["error"] == "no_rows_parsed"


def test_inflation_is_derived_from_the_index_level(db_engine, tmp_path):
    path = _write_csv(tmp_path, [
        "USA,1900,0.10,0.04,0.02,100",
        "USA,1901,0.10,0.04,0.02,110",
    ])
    assert jst_ingest.run_ingest(csv_path=path)["ok"] is True
    with db_engine.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT year, nominal_return FROM asset_return_annual "
            "WHERE asset_class='inflation' ORDER BY year"
        )).fetchall())
    # No prior index in 1900, so no inflation for it. 1901 is 10%.
    assert 1900 not in rows
    assert rows[1901] == pytest.approx(0.10)


def test_inflation_does_not_span_a_gap_in_the_index(db_engine, tmp_path):
    """A chained rate across a missing year would invent an enormous one."""
    path = _write_csv(tmp_path, [
        "USA,1900,0.10,0.04,0.02,100",
        "USA,1903,0.10,0.04,0.02,200",
        "USA,1904,0.10,0.04,0.02,210",
    ])
    jst_ingest.run_ingest(csv_path=path)
    with db_engine.connect() as conn:
        years = [r[0] for r in conn.execute(text(
            "SELECT year FROM asset_return_annual WHERE asset_class='inflation'"
        )).fetchall()]
    assert 1903 not in years, "inflation was chained across a three-year hole"
    assert years == [1904]


def test_real_return_is_paired_with_its_own_country_and_year(db_engine, tmp_path):
    path = _write_csv(tmp_path, [
        "USA,1900,0.10,0.04,0.02,100",
        "USA,1901,0.10,0.04,0.02,110",
        "GBR,1900,0.10,0.04,0.02,100",
        "GBR,1901,0.10,0.04,0.02,200",
    ])
    jst_ingest.run_ingest(csv_path=path)
    with db_engine.connect() as conn:
        rows = {
            (r[0], r[1]): r[2] for r in conn.execute(text(
                "SELECT country_iso, year, real_return FROM asset_return_annual "
                "WHERE asset_class='equity' AND year=1901"
            )).fetchall()
        }
    # Same 10% nominal, deflated by each country's own inflation.
    assert rows[("USA", 1901)] == pytest.approx(1.10 / 1.10 - 1)
    assert rows[("GBR", 1901)] == pytest.approx(1.10 / 2.00 - 1)


def test_ingest_is_idempotent(db_engine, tmp_path):
    path = _write_csv(tmp_path, [
        "USA,1900,0.10,0.04,0.02,100",
        "USA,1901,0.12,0.04,0.02,110",
    ])
    first = jst_ingest.run_ingest(csv_path=path)
    second = jst_ingest.run_ingest(csv_path=path)
    assert first["rows_written"] == second["rows_written"]
    with db_engine.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM asset_return_annual")).scalar()
    assert total == first["rows_written"]


def test_the_bill_series_is_recorded_as_a_rate_not_a_total_return(db_engine, tmp_path):
    """It is used as a return; the difference is stated rather than assumed."""
    path = _write_csv(tmp_path, ["USA,1900,0.10,0.04,0.02,100"])
    jst_ingest.run_ingest(csv_path=path)
    with db_engine.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT asset_class, is_total_return FROM asset_return_series"
        )).fetchall())
    assert rows["bill"] == 0
    assert rows["equity"] == 1
    assert rows["bond_long"] == 1


def test_absent_asset_classes_are_named(db_engine, tmp_path):
    """Gold is not in this source. The absence is reported, not discovered."""
    path = _write_csv(tmp_path, ["USA,1900,0.10,0.04,0.02,100"])
    result = jst_ingest.run_ingest(csv_path=path)
    assert "gold" in result["absent_from_source"]


def test_malformed_rows_are_skipped_without_killing_the_load(db_engine, tmp_path):
    path = _write_csv(tmp_path, [
        "USA,notayear,0.10,0.04,0.02,100",
        ",1900,0.10,0.04,0.02,100",
        "USA,1900,0.10,0.04,0.02,100",
        "USA,1901,broken,0.04,0.02,110",
    ])
    result = jst_ingest.run_ingest(csv_path=path)
    assert result["ok"] is True
    with db_engine.connect() as conn:
        equities = conn.execute(text(
            "SELECT COUNT(*) FROM asset_return_annual WHERE asset_class='equity'"
        )).scalar()
    assert equities == 1  # 1900 only; 1901's equity value was unreadable
