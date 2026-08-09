# tests/test_industry_outlook_ledger.py
"""Tests for the industry_outlook forward-claim ledger (prereg §9).

Write-once sealing, unmapped-claim handling, maturity gating, and end-to-end
scoring against a synthetic Sharadar panel (reusing the S1 test generator).
"""
from __future__ import annotations

import gzip
import json

import pytest
from sqlalchemy import create_engine, text

from app.research import industry_outlook_ledger as iol
from tests.test_sector_trajectory import _synthetic_panel


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'l.db'}")
    with eng.connect() as conn:
        conn.execute(text(
            "CREATE TABLE industry_outlook (as_of_date TEXT, industry TEXT, "
            "demand_growth_12m REAL, demand_growth_3y REAL, "
            "margin_direction TEXT, demand_supply_balance REAL, "
            "confidence_score REAL)"))
        conn.execute(text(
            "INSERT INTO industry_outlook VALUES "
            "('2015-06-30', 'Test Group', 0.08, 0.06, 'stable', 0.2, 0.55), "
            "('2015-06-30', 'Unknown Group', 0.05, 0.04, 'expanding', 0.0, 0.4), "
            "('2025-06-30', 'Test Group', 0.09, 0.07, 'stable', 0.1, 0.5)"))
        conn.commit()
    return eng


@pytest.fixture
def panel_path(tmp_path):
    p = tmp_path / "panel.json.gz"
    with gzip.open(p, "wt") as f:
        json.dump(_synthetic_panel(n_ind=4, n_firms=25), f)
    return str(p)


def test_seal_write_once_and_unmapped(db, monkeypatch):
    monkeypatch.setitem(iol.INDUSTRY_MAP, "Test Group", ["IND00", "IND01"])
    with db.connect() as conn:
        out = iol.seal(conn, today="2026-08-09")
        assert out == {"ok": True, "sealed": 3, "already_sealed": 0,
                       "unmapped": 1, "total_claims": 3}
        out2 = iol.seal(conn, today="2026-08-10")   # idempotent
        assert out2["sealed"] == 0 and out2["already_sealed"] == 3
        rows = conn.execute(text(
            "SELECT industry, status, unscoreable_reason "
            "FROM industry_outlook_ledger ORDER BY industry, as_of_date")).fetchall()
        by_ind = {(r[0], r[1]) for r in rows}
        assert ("Unknown Group", "unscoreable") in by_ind
        assert ("Test Group", "open") in by_ind
        reason = [r[2] for r in rows if r[0] == "Unknown Group"][0]
        assert "mapping" in reason


def test_score_maturity_and_metrics(db, panel_path, monkeypatch):
    monkeypatch.setitem(iol.INDUSTRY_MAP, "Test Group", ["IND00", "IND01"])
    with db.connect() as conn:
        iol.seal(conn, today="2026-08-09")
        out = iol.score(conn, panel_path, today="2026-08-09")
        assert out["claims_scored"] == 1        # only the 2015 mapped claim
        r = conn.execute(text(
            "SELECT status, scored_12m_json, scored_3y_json FROM "
            "industry_outlook_ledger WHERE industry='Test Group' "
            "AND as_of_date='2015-06-30'")).fetchone()
        assert r[0] == "resolved"               # both horizons matured
        s12, s3y = json.loads(r[1]), json.loads(r[2])
        for s in (s12, s3y):
            assert "realized_G" in s and "abs_err" in s
            assert "beats_flag_vs_climatology" in s
            assert "abs_err_persistence" in s
            assert isinstance(s["margin_dir_hit"], bool)
        # the 2025 claim is immature -> untouched and still open
        r2 = conn.execute(text(
            "SELECT status, scored_12m_json FROM industry_outlook_ledger "
            "WHERE as_of_date='2025-06-30'")).fetchone()
        assert r2[0] == "open" and r2[1] is None
        # idempotent re-score
        out2 = iol.score(conn, panel_path, today="2026-08-09")
        assert out2["claims_scored"] == 0
        st_out = iol.status(conn)
        assert st_out["by_status"] == {"open": 1, "resolved": 1,
                                       "unscoreable": 1}


def test_pit_cutoff_in_controls(db, panel_path, monkeypatch):
    """Controls at the claim's as_of use only datekey <= as_of: a mid-2015
    claim must not see FY2015 (filed 2016-03-15)."""
    monkeypatch.setitem(iol.INDUSTRY_MAP, "Test Group", ["IND00", "IND01"])
    import app.evals.sector_trajectory as st
    panel = st.Panel(st.load_panel(panel_path))
    s_mid2015 = iol._union_pit_growth(panel, ["IND00", "IND01"], "2015-06-30")
    s_mid2016 = iol._union_pit_growth(panel, ["IND00", "IND01"], "2016-06-30")
    assert len(s_mid2016) == len(s_mid2015) + 1
