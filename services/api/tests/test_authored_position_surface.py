"""The authored position, and the two ways it can be read wrong.

`fetch_authored_position` answers "where did the analyst's case sit relative to
the range the price allows, at the moment it was published". Two failure modes
matter more than the happy path:

  1. A missing position must stay missing. Every symbol not re-analysed since
     the position columns landed has none, and rendering that as `on_frontier`
     would silently claim agreement with the price on the strength of no data.
  2. The position must be READ, never recomputed. The frontier moves with spot
     and far more with kernel config, so a recomputed position answers a
     different question than the run authored.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def _row(conn, **kw):
    cols = ("symbol", "region", "run_ts", "model_version", "scenario",
            "growth_cagr", "frontier_position", "frontier_cagr_lo",
            "frontier_cagr_hi", "distance_outside_pp")
    vals = {c: kw.get(c) for c in cols}
    conn.execute(text(
        f"INSERT INTO forecast_assumptions ({','.join(cols)}) "
        f"VALUES ({','.join(':' + c for c in cols)})"), vals)


def test_absent_position_is_none_not_on_frontier(db, monkeypatch):
    """The whole point: no row must not become 'we agree with the price'."""
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db)
    with db.connect() as c:
        # A row exists for the symbol, but pre-dates position recording.
        _row(c, symbol="AAPL", region="us", run_ts="2026-08-01",
             model_version="lead_analyst:v1", scenario="base",
             growth_cagr=0.12, frontier_position=None)
        c.commit()
    assert al.fetch_authored_position("AAPL") is None


def test_reads_latest_base_scenario(db, monkeypatch):
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db)
    with db.connect() as c:
        _row(c, symbol="AMD", region="us", run_ts="2026-07-01",
             model_version="lead_analyst:v1", scenario="base",
             growth_cagr=0.10, frontier_position="on_frontier",
             frontier_cagr_lo=0.05, frontier_cagr_hi=0.20,
             distance_outside_pp=0.0)
        _row(c, symbol="AMD", region="us", run_ts="2026-08-01",
             model_version="lead_analyst:v1", scenario="base",
             growth_cagr=0.20, frontier_position="off_frontier",
             frontier_cagr_lo=0.339, frontier_cagr_hi=0.469,
             distance_outside_pp=13.9)
        # A bull row on the same run must not win over base.
        _row(c, symbol="AMD", region="us", run_ts="2026-08-01",
             model_version="lead_analyst:v1", scenario="bull",
             growth_cagr=0.40, frontier_position="on_frontier",
             frontier_cagr_lo=0.339, frontier_cagr_hi=0.469,
             distance_outside_pp=0.0)
        c.commit()

    p = al.fetch_authored_position("AMD")
    assert p is not None
    assert p["scenario"] == "base"
    assert p["as_of"] == "2026-08-01"
    assert p["frontier_position"] == "off_frontier"
    assert p["authored_growth_cagr"] == pytest.approx(0.20)
    assert p["distance_outside_pp"] == pytest.approx(13.9)


def test_position_is_read_not_recomputed(db, monkeypatch):
    """Stored 'off_frontier' survives even when the stored bounds would, if
    re-evaluated today, put the growth inside. Guards against someone
    'helpfully' recomputing at read time."""
    import app.engines.assumption_ledger as al
    monkeypatch.setattr(al, "get_engine", lambda: db)
    with db.connect() as c:
        _row(c, symbol="XYZ", region="us", run_ts="2026-08-01",
             model_version="lead_analyst:v1", scenario="base",
             growth_cagr=0.10, frontier_position="off_frontier",
             frontier_cagr_lo=0.05, frontier_cagr_hi=0.20,   # 0.10 IS inside
             distance_outside_pp=4.2)
        c.commit()
    p = al.fetch_authored_position("XYZ")
    assert p["frontier_position"] == "off_frontier", (
        "position was recomputed from the bounds instead of read as stored"
    )
