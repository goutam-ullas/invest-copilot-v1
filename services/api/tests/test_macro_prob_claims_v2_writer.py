# tests/test_macro_prob_claims_v2_writer.py
"""Tests for the v2 contraction-claim writer (climatology-only, frozen)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines import macro_prob_claims_v2 as w


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'c.db'}")
    with eng.connect() as conn:
        conn.execute(text(
            "CREATE TABLE macro_prob_claims (id INTEGER PRIMARY KEY "
            "AUTOINCREMENT, region TEXT, subject TEXT, target_period TEXT, "
            "claim_date TEXT, center REAL, quantiles_json TEXT, band80_lo "
            "REAL, band80_hi REAL, basis_json TEXT, model_version TEXT, "
            "content_hash TEXT UNIQUE, status TEXT DEFAULT 'open', realized "
            "REAL, crps REAL, crps_climatology REAL, coverage_hit_80 "
            "INTEGER, resolved_at TEXT)"))
        conn.execute(text(
            "CREATE TABLE macro_expectations (region TEXT, source TEXT, "
            "subject TEXT, target_period TEXT, vintage_date TEXT, value REAL)"))
        rows = []
        # two regions, targets 2000-2024, each 'realized' by a vintage T+1-04
        for region, contract_every in (("us", 5), ("gb", 4)):
            for ty in range(2000, 2025):
                g = -1.5 if ty % contract_every == 0 else 2.0
                rows.append({"region": region, "source": "weo",
                             "subject": "gdp_growth",
                             "target_period": f"{ty}-12-31",
                             "vintage_date": f"{ty + 1}-04-15", "value": g})
        conn.execute(text(
            "INSERT INTO macro_expectations (region, source, subject, "
            "target_period, vintage_date, value) VALUES (:region, :source, "
            ":subject, :target_period, :vintage_date, :value)"), rows)
        conn.commit()
    return eng


def test_disabled_by_default(db):
    assert w.seal_contraction_claims(db) == {
        "ok": True, "skipped": True, "reason": "feature_disabled"}


def test_seal_resolve_roundtrip(db, monkeypatch):
    monkeypatch.setattr(w, "V2_ENABLED", True)
    out = w.seal_contraction_claims(db, today="2020-12-31")
    assert out["ok"] and out["sealed"] == 6          # 2 regions x 3 horizons
    out2 = w.seal_contraction_claims(db, today="2020-12-31")
    assert out2["sealed"] == 0 and out2["already_sealed"] == 6  # write-once
    with db.connect() as conn:
        r = conn.execute(text(
            "SELECT center, basis_json FROM macro_prob_claims WHERE "
            "region='us' AND basis_json LIKE '%\"horizon_years\": 1%'"
        )).fetchone()
    basis = json.loads(r[1])
    assert basis["rule"] == "climatology_only(lambda=0)"
    assert basis["lambda"] == 0.0
    # us contracts every 5th year -> 1y climatology ~0.2 (pooled while <20 obs)
    assert 0.02 <= r[0] <= 0.6
    # resolution: 2021-2023 windows fully known by 2025
    res = w.resolve_contraction_claims(db, today="2025-06-30")
    assert res["ok"] and res["resolved"] == 6
    with db.connect() as conn:
        rows = conn.execute(text(
            "SELECT realized, crps FROM macro_prob_claims "
            "WHERE status='resolved'")).fetchall()
    assert len(rows) == 6
    for realized, crps in rows:
        assert realized in (0.0, 1.0) and 0.0 <= crps <= 1.0
    # us 2021..2023: contraction at 2020? window starts 2021 -> 2025 divisible
    # by 5 is outside; check gb h3 window 2021-23: 2024%4==0 outside, none
    # inside -> gb h1 (2021) outcome 0
    with db.connect() as conn:
        gb1 = conn.execute(text(
            "SELECT realized FROM macro_prob_claims WHERE region='gb' AND "
            "basis_json LIKE '%\"horizon_years\": 1%'")).fetchone()
    assert gb1[0] == 0.0
