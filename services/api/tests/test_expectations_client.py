# tests/test_expectations_client.py
"""Phase 5.1: WEO vintage-forecast ingest (fixtures, no network)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.macro_sources import expectations_client as ec


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(ec, "get_engine", lambda: eng)
    return eng


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _edition_payload(edition_year: int, usa_2025: float, indexed_at: str | None = None):
    """Two series (USA gdp, JPN cpi) with history + forecast years."""
    years = [str(y) for y in range(edition_year - 3, edition_year + 6)]
    return {
        "series": {
            "docs": [
                {
                    "series_code": "USA.NGDP_RPCH.pcent_change",
                    "indexed_at": indexed_at,
                    "period": years,
                    "value": [1.0] * (len(years) - 1) + [usa_2025],
                },
                {
                    "series_code": "JPN.PCPIPCH.pcent_change",
                    "indexed_at": indexed_at,
                    "period": years,
                    "value": [2.0] * len(years),
                },
                {"series_code": "XXX.BOGUS.u", "period": years, "value": [9.9] * len(years)},
            ]
        }
    }


def test_fetch_edition_parses_and_bounds_targets(monkeypatch):
    monkeypatch.setattr(
        ec.requests, "get", lambda url, params=None, timeout=None: _FakeResp(_edition_payload(2024, 2.5))
    )
    rows = ec.fetch_weo_edition("2024-10")
    regions = {r["region"] for r in rows}
    assert regions == {"us", "jp"}  # bogus code dropped
    years = sorted({r["target_year"] for r in rows})
    assert years[0] == 2023 and years[-1] == 2029  # vintage-1 .. vintage+5


def test_vintage_date_uses_mirror_availability_and_conservative_fallback(monkeypatch):
    monkeypatch.setattr(
        ec.requests, "get",
        lambda url, params=None, timeout=None: _FakeResp(
            _edition_payload(2024, 2.5, indexed_at="2024-10-31T02:17:18Z")
        ),
    )
    rows = ec.fetch_weo_edition("2024-10")
    assert ec._vintage_date("2024-10", rows) == "2024-10-31"
    assert ec._vintage_date("2024-04", []) == "2024-04-30"


def test_run_ingest_seals_and_is_idempotent(db_engine, monkeypatch):
    calls = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        calls["n"] += 1
        return _FakeResp(_edition_payload(2024, 2.5))

    monkeypatch.setattr(ec.requests, "get", fake_get)
    # bypass the "already ingested" skip threshold (fixture has 2 series, not 44)
    monkeypatch.setattr(ec, "WEO_COUNTRIES", {"USA": "us", "JPN": "jp"})

    r1 = ec.run_weo_ingest(editions=["2024-10"])
    assert r1["ok"] is True and r1["rows_written"] > 0 and r1["ingest_seal_hash"]
    assert r1["historical_vintage_timing"].startswith("dbnomics_indexed_at")

    r2 = ec.run_weo_ingest(editions=["2024-10"])
    assert r2["ok"] is True and r2["rows_written"] == 0 and r2["editions_skipped"] == 1

    with db_engine.connect() as conn:
        n_seal = conn.execute(
            text("SELECT count(*) FROM macro_ingest_seal WHERE source_group='expectations'")
        ).scalar()
        dates = conn.execute(
            text("SELECT DISTINCT vintage_date FROM macro_expectations WHERE source='imf_weo'")
        ).fetchall()
    assert n_seal >= 1
    assert {str(row[0])[:10] for row in dates} == {"2024-10-31"}


def test_ingest_replaces_legacy_inferred_date_with_bound_availability(db_engine, monkeypatch):
    monkeypatch.setattr(
        ec.requests, "get",
        lambda url, params=None, timeout=None: _FakeResp(
            _edition_payload(2024, 2.5, indexed_at="2024-10-31T02:17:18Z")
        ),
    )
    monkeypatch.setattr(ec, "WEO_COUNTRIES", {"USA": "us", "JPN": "jp"})
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO macro_expectations "
                "(region, source, subject, target_period, vintage_date, value) "
                "VALUES ('us','imf_weo','gdp_growth','2025-12-31','2024-10-15',2.0)"
            )
        )
        conn.commit()

    out = ec.run_weo_ingest(editions=["2024-10"])
    assert out["ok"] is True
    with db_engine.connect() as conn:
        dates = conn.execute(
            text("SELECT DISTINCT vintage_date FROM macro_expectations WHERE source='imf_weo'")
        ).fetchall()
    assert {str(row[0])[:10] for row in dates} == {"2024-10-31"}


def test_fetch_expectation_path_is_vintage_pit(db_engine):
    with db_engine.connect() as conn:
        rows = []
        for vdate, val in (("2024-04-15", 2.0), ("2024-10-15", 3.0)):
            for year in (2024, 2025):
                rows.append({"r": "us", "sub": "gdp_growth", "tp": f"{year}-12-31", "v": vdate, "val": val})
        conn.execute(
            text(
                "INSERT INTO macro_expectations (region, source, subject, target_period, vintage_date, value) "
                "VALUES (:r, 'imf_weo', :sub, :tp, :v, :val)"
            ),
            rows,
        )
        conn.commit()

    # before any vintage -> empty; between vintages -> April; after October -> October
    assert ec.fetch_expectation_path("us", "gdp_growth", "2024-01-01") == {}
    assert ec.fetch_expectation_path("us", "gdp_growth", "2024-06-01") == {2024: 2.0, 2025: 2.0}
    assert ec.fetch_expectation_path("us", "gdp_growth", "2025-01-01") == {2024: 3.0, 2025: 3.0}
