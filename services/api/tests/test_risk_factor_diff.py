"""Phase B — year-over-year risk-factor diff.

Seeds two filing_risk_factors rows (prior + current) and asserts the diff
classifies new / dropped / persisted / escalated risks and computes the
boilerplate ratio. Also covers the single-filing (no prior) and empty cases.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.risk_factor_diff import compute_risk_factor_diff, fetch_risk_factor_diff


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def _insert(conn, symbol, as_of, tech=None, comp=None):
    conn.execute(text("""
        INSERT INTO filing_risk_factors
          (symbol, as_of, accession_no, technology_risk, regulatory_risk,
           competitive_risk, supply_chain_risk, macro_risk, operational_risk,
           disruption_flag, summary, model_version)
        VALUES (:s, :a, :acc, :tech, '[]', :comp, '[]', '[]', '[]', 0, '', 'v1')
    """), {"s": symbol, "a": as_of, "acc": f"acc-{as_of}",
           "tech": json.dumps(tech or []), "comp": json.dumps(comp or [])})


def test_diff_classifies_new_dropped_persisted_escalated(db_engine):
    with db_engine.connect() as conn:
        # PRIOR filing
        _insert(conn, "TEST", "2024-11-01",
                tech=[
                    {"title": "Dependence on third party chip foundries", "description": "TSMC concentration", "severity": "medium"},
                    {"title": "Legacy product obsolescence", "description": "old skus", "severity": "low"},
                ],
                comp=[{"title": "Intense competition in cloud", "description": "hyperscalers", "severity": "medium"}])
        # CURRENT filing: foundry risk escalated, legacy dropped, a NEW AI-regulation risk, competition persists
        _insert(conn, "TEST", "2025-11-01",
                tech=[
                    {"title": "Dependence on third party chip foundries", "description": "TSMC concentration Taiwan", "severity": "high"},
                    {"title": "Generative AI model safety regulation", "description": "new EU AI act exposure", "severity": "high"},
                ],
                comp=[{"title": "Intense competition in cloud", "description": "hyperscalers pricing", "severity": "medium"}])
        conn.commit()
        d = compute_risk_factor_diff("TEST", conn)

    assert d and d["ok"] and d["has_prior"]
    # foundry (escalated, still persisted) + competition (persisted) = 2 persisted
    assert d["n_persisted"] == 2, d
    assert d["n_escalated"] == 1, d
    assert any("foundr" in e["title"].lower() for e in d["escalated"])
    # the AI-regulation risk is new
    assert d["n_new"] == 1, d
    assert any("ai" in n["title"].lower() for n in d["new_risks"])
    # legacy product dropped
    assert d["n_dropped"] == 1, d
    # boilerplate ratio = persisted(2) / current(3: foundry + AI-reg + competition)
    assert d["n_current"] == 3, d
    assert d["boilerplate_ratio"] == pytest.approx(0.667, abs=1e-3)


def test_single_filing_has_no_prior(db_engine):
    with db_engine.connect() as conn:
        _insert(conn, "ONE", "2025-11-01",
                tech=[{"title": "Some risk", "description": "x", "severity": "low"}])
        conn.commit()
        d = compute_risk_factor_diff("ONE", conn)
    assert d and d["ok"] and d["has_prior"] is False


def test_no_rows_returns_none(db_engine):
    with db_engine.connect() as conn:
        assert compute_risk_factor_diff("NOPE", conn) is None


def test_fetch_wrapper(monkeypatch, db_engine):
    monkeypatch.setattr("app.engines.risk_factor_diff.get_engine", lambda: db_engine)
    assert fetch_risk_factor_diff("NOPE") is None


def test_disabled_flag(monkeypatch, db_engine):
    monkeypatch.setattr("app.engines.risk_factor_diff.RISK_FACTOR_DIFF_ENABLED", False)
    with db_engine.connect() as conn:
        assert compute_risk_factor_diff("TEST", conn) is None
