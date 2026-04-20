# services/api/tests/test_llm_judge.py
"""Phase 7.12c — tests for LLM-as-judge wiring.

Mocks the Claude call via _call_claude so tests are fast + deterministic.
Covers:
  - projection shape (what the judge sees)
  - golden-symbol archetype lookup
  - cache short-circuit via llm_judge_scores
  - score clamping (0-3)
  - archetype_fit nulled for non-golden symbols
  - result-dict shape
  - migration creates the table
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import llm_judge
from app.migrations.runner import run_migrations


def _sample_checklist() -> dict:
    return {
        "per_scenario_assumptions": {
            "bull": {
                "catalyst": "FSD Unsupervised Q4 2026 with 20% attach rate",
                "rationale": "Bull rationale here",
                "evidence_citations": ["cite_A", "cite_B"],
            },
            "base": {
                "catalyst": "Vehicle unit growth 8% YoY",
                "rationale": "Base rationale here",
                "evidence_citations": ["cite_A", "cite_B"],
            },
            "bear": {
                "catalyst": "China share loss + price war",
                "rationale": "Bear rationale here",
                "evidence_citations": ["cite_A", "cite_B"],
            },
        },
        "modeling_frame": {"business_model": "platform_network_effects"},
        "thesis_canonical": "Thesis chains FSD catalyst with $X/share + base case.",
        "variant_perception": "Consensus underweights robotaxi optionality — our bull case explicitly cites FSD Unsupervised.",
    }


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    """Fresh SQLite DB with migrations applied — gives us llm_judge_scores.

    analyst_rankings isn't created by migrations in this codebase (it's
    produced lazily by the writer path), so we create the minimal columns
    the judge needs inline for test isolation.
    """
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                user_id TEXT,
                analyst_view TEXT,
                conviction INTEGER,
                upside_pct REAL,
                run_ts TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                thesis TEXT,
                model_version TEXT,
                updated_at TEXT
            )
        """))
    monkeypatch.setattr(llm_judge, "get_engine", lambda: eng)
    return eng


# ---------------------------------------------------------------------------
# Projection shape
# ---------------------------------------------------------------------------

def test_projection_extracts_only_qualitative_fields():
    checklist = _sample_checklist()
    # Add extra fields that should NOT appear in the projection
    checklist["per_scenario_method_prices"] = {"bear": {"dcf": 1}, "base": {}, "bull": {}}
    checklist["reverse_dcf"] = {"implied_growth_5y": 0.15}
    checklist["llm_usage"] = {"estimated_cost_usd": 2.54}

    projection = llm_judge._project_for_judge("TSLA", checklist)
    assert projection["symbol"] == "TSLA"
    assert projection["archetype"] == "hypergrowth_consumer"  # from golden fixture
    assert projection["business_model"] == "platform_network_effects"
    assert "FSD" in projection["per_scenario_assumptions"]["bull"]["catalyst"]
    # Should NOT leak non-qualitative fields
    assert "per_scenario_method_prices" not in projection
    assert "reverse_dcf" not in projection
    assert "llm_usage" not in projection


def test_non_golden_symbol_projection_has_null_archetype():
    projection = llm_judge._project_for_judge("UNKNOWN_TICKER", _sample_checklist())
    assert projection["archetype"] is None


# ---------------------------------------------------------------------------
# Score clamping + archetype_fit null-out
# ---------------------------------------------------------------------------

def test_judge_clamps_out_of_range(monkeypatch, db_engine):
    """Sonnet occasionally returns 4+; clamp to 0-3."""
    def _fake_claude(system, user, schema_hint, model):
        return {
            "catalyst_specificity": 5,       # out of range → clamp to 3
            "variant_perception_depth": -1,  # out of range → clamp to 0
            "thesis_catalyst_chain": 2,
            "archetype_fit": 3,
            "rationale": "x",
        }
    monkeypatch.setattr(llm_judge, "_call_claude", _fake_claude)

    r = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T00:00:00+00:00", model_version="lead_analyst:v1",
        persist=True, force=True,
    )
    assert r["catalyst_specificity"] == 3
    assert r["variant_perception_depth"] == 0
    assert r["thesis_catalyst_chain"] == 2
    assert r["archetype_fit"] == 3


def test_archetype_fit_nulled_for_non_golden(monkeypatch, db_engine):
    def _fake_claude(system, user, schema_hint, model):
        return {
            "catalyst_specificity": 2,
            "variant_perception_depth": 2,
            "thesis_catalyst_chain": 2,
            "archetype_fit": 3,  # non-golden symbol — should be nulled
            "rationale": "x",
        }
    monkeypatch.setattr(llm_judge, "_call_claude", _fake_claude)

    r = llm_judge.judge_verdict(
        symbol="UNKNOWN_TICKER", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T00:00:00+00:00", model_version="lead_analyst:v1",
        persist=False, force=True,
    )
    assert r["archetype_fit"] is None
    assert r["catalyst_specificity"] == 2


# ---------------------------------------------------------------------------
# Persistence + cache short-circuit
# ---------------------------------------------------------------------------

def test_judge_persists_and_caches(monkeypatch, db_engine):
    call_count = {"n": 0}

    def _fake_claude(system, user, schema_hint, model):
        call_count["n"] += 1
        return {
            "catalyst_specificity": 2,
            "variant_perception_depth": 3,
            "thesis_catalyst_chain": 2,
            "archetype_fit": 2,
            "rationale": "Cached test",
        }
    monkeypatch.setattr(llm_judge, "_call_claude", _fake_claude)

    r1 = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T12:00:00+00:00", model_version="lead_analyst:v1",
        persist=True,
    )
    assert r1["cached"] is False
    assert call_count["n"] == 1

    # Row should exist
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT catalyst_specificity FROM llm_judge_scores WHERE symbol = 'TSLA'"
        )).fetchone()
    assert row is not None and row[0] == 2

    # Second call same (symbol, run_ts, judge_model) → cache hit, no new LLM call
    r2 = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T12:00:00+00:00", model_version="lead_analyst:v1",
        persist=True,
    )
    assert r2["cached"] is True
    assert call_count["n"] == 1  # not re-called

    # force=True bypasses cache
    r3 = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T12:00:00+00:00", model_version="lead_analyst:v1",
        persist=True, force=True,
    )
    assert r3["cached"] is False
    assert call_count["n"] == 2


# ---------------------------------------------------------------------------
# Graceful handling of bad input
# ---------------------------------------------------------------------------

def test_judge_handles_empty_checklist():
    r = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=None,
        run_ts="x", model_version="v1", persist=False,
    )
    assert "error" in r


def test_judge_handles_malformed_json_string():
    r = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist="not-json",
        run_ts="x", model_version="v1", persist=False,
    )
    assert "error" in r


def test_judge_handles_llm_error(monkeypatch, db_engine):
    def _raising_claude(system, user, schema_hint, model):
        raise llm_judge.LLMError("API down")
    monkeypatch.setattr(llm_judge, "_call_claude", _raising_claude)

    r = llm_judge.judge_verdict(
        symbol="TSLA", region="us", checklist=_sample_checklist(),
        run_ts="2026-04-20T00:00:00+00:00", model_version="v1",
        persist=True, force=True,
    )
    assert "error" in r
    # No row should have been inserted on LLM failure
    with db_engine.connect() as conn:
        row = conn.execute(text("SELECT COUNT(*) FROM llm_judge_scores")).fetchone()
    assert row[0] == 0


# ---------------------------------------------------------------------------
# Golden fixture lookup
# ---------------------------------------------------------------------------

def test_archetype_for_known_symbols():
    # Must match the fixture
    assert llm_judge._archetype_for("TSLA") == "hypergrowth_consumer"
    assert llm_judge._archetype_for("JPM") == "financial_services"
    assert llm_judge._archetype_for("XOM") == "cyclical_commodity"
    assert llm_judge._archetype_for("NOTASYMBOL") is None


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

def test_migration_creates_llm_judge_scores(db_engine):
    with db_engine.connect() as conn:
        # Insert a row and read it back to confirm schema is correct
        conn.execute(text("""
            INSERT INTO llm_judge_scores
              (symbol, region, run_ts, model_version, judge_model,
               catalyst_specificity, variant_perception_depth,
               thesis_catalyst_chain, archetype_fit, rationale)
            VALUES ('AAPL', 'us', 'ts1', 'v1', 'sonnet',
                    2, 3, 2, 2, 'ok')
        """))
        conn.commit()
        row = conn.execute(text("""
            SELECT catalyst_specificity, variant_perception_depth, archetype_fit
            FROM llm_judge_scores WHERE symbol = 'AAPL'
        """)).fetchone()
    assert row == (2, 3, 2)


# ---------------------------------------------------------------------------
# judge_sample — sampling + aggregation
# ---------------------------------------------------------------------------

def test_judge_sample_skips_when_no_rows(db_engine, monkeypatch):
    # Don't mock _call_claude — it shouldn't be invoked when there's no data
    r = llm_judge.judge_sample(sample_size=5, region="us", persist=False)
    assert r.get("ok") is True
    assert r.get("skipped") is True
    assert r.get("sampled", 0) == 0


def test_judge_sample_aggregates(db_engine, monkeypatch):
    # Seed 3 Phase 7.5+ rows (analyst_rankings created in fixture)
    with db_engine.begin() as conn:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        for sym in ("TSLA", "JPM", "AAPL"):
            conn.execute(text("""
                INSERT INTO analyst_rankings
                  (symbol, region, run_ts, checklist_json, model_version)
                VALUES (:s, 'us', :t, :c, 'lead_analyst:v1')
            """), {"s": sym, "t": now, "c": json.dumps(_sample_checklist())})

    def _fake_claude(system, user, schema_hint, model):
        return {
            "catalyst_specificity": 2,
            "variant_perception_depth": 2,
            "thesis_catalyst_chain": 2,
            "archetype_fit": 3,
            "rationale": "test",
        }
    monkeypatch.setattr(llm_judge, "_call_claude", _fake_claude)

    r = llm_judge.judge_sample(sample_size=3, region="us", persist=True,
                               golden_weight=3)
    assert r["ok"] is True
    assert r["sampled"] == 3
    assert r["averages"]["catalyst_specificity"] == 2.0
    # TSLA + JPM are golden (2/3). With weight 3 they're over-represented,
    # but sampled == 3 unique symbols so golden_share should be 2/3.
    assert r["golden_share"] >= 2 / 3 - 0.01
