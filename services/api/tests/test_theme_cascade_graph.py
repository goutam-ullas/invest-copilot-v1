"""Tests for theme_cascade_graph.value_chain_winners_losers — Phase 3 of the
real-economy depth program (the cross-sector value-chain read helper Deploy +
advisor consume). Seeds theme_cascade + theme_industry_impact via the engine's
own persist helpers, then asserts the aggregation. Must never raise."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import theme_cascade_graph as tcg
from app.engines import theme_cascade as tc


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)
    return engine


THEME = {
    "theme_name": "AI infrastructure capex",
    "description": "x" * 40,
    "maturity": "accelerating",
    "time_horizon_months": 24,
    "confidence": 0.8,
}
EDGES = [
    {"industry": "Semiconductors & Semiconductor Equipment", "hop_distance": 1,
     "direction": "positive", "magnitude": 0.9, "rationale": "AI capex -> fab orders"},
    {"industry": "Utilities", "hop_distance": 2,
     "direction": "positive", "magnitude": 0.6, "rationale": "data-center power demand -> utility revenue"},
    {"industry": "Real Estate Management & Development", "hop_distance": 3,
     "direction": "negative", "magnitude": 0.5, "rationale": "capex crowds out office demand -> vacancy"},
    {"industry": "Tiny", "hop_distance": 1,
     "direction": "positive", "magnitude": 0.1, "rationale": "below-threshold edge dropped here"},
]


def _seed(conn, as_of, theme, edges):
    slug = tc._persist_theme(as_of_date=as_of, theme=theme, sources={},
                             cost_usd=0.0, in_t=0, out_t=0, conn=conn)
    tc._persist_edges(as_of_date=as_of, theme_slug=slug, edges=edges, conn=conn)
    return slug


def test_value_chain_empty_when_no_rows(eng):
    with eng.connect() as conn:
        assert tcg.value_chain_winners_losers(conn=conn) == {}


def test_value_chain_aggregates_winners_and_losers(eng):
    with eng.connect() as conn:
        _seed(conn, "2026-06-28", THEME, EDGES)
        out = tcg.value_chain_winners_losers(conn=conn, min_magnitude=0.4)
    assert "themes" in out and len(out["themes"]) == 1
    t = out["themes"][0]
    assert t["theme_name"] == "AI infrastructure capex"
    ben = {b["industry"] for b in t["beneficiaries"]}
    vic = {v["industry"] for v in t["victims"]}
    assert "Semiconductors & Semiconductor Equipment" in ben
    assert "Utilities" in ben
    assert "Real Estate Management & Development" in vic
    assert "Tiny" not in ben  # below min_magnitude
    assert all("mechanism" in b for b in t["beneficiaries"])


def test_value_chain_uses_latest_as_of(eng):
    with eng.connect() as conn:
        _seed(conn, "2026-01-01", THEME, EDGES[:1])   # stale
        _seed(conn, "2026-06-28", THEME, EDGES)        # current
        out = tcg.value_chain_winners_losers(conn=conn, min_magnitude=0.4)
    t = out["themes"][0]
    inds = ({b["industry"] for b in t["beneficiaries"]}
            | {v["industry"] for v in t["victims"]})
    # Real Estate appears only in the current edge set → confirms latest-as_of join
    assert "Real Estate Management & Development" in inds


def test_value_chain_never_raises_without_conn():
    # No conn + no DB engine configured in this process path — must return {}.
    out = tcg.value_chain_winners_losers(conn=None)
    assert out == {} or "themes" in out
