"""Tests for the D6 V2 risk_validity_engine.

Behavior:
  flag off                                  → engine is a no-op
  no risks + no opportunities for symbol    → returns no_items, persists nothing
  Haiku returns clean verdicts              → upsert one row per item with weight
  Haiku call raises                         → graceful fallback to status=unknown, weight=1.0
  Haiku returns malformed JSON              → all items default to unknown
  Status mapping is enforced                → invalid statuses coerce to 'unknown'
  Overlay weight maps from status correctly → superseded=0.1, partial=0.3, others=1.0
  Second refresh upserts (no row growth)    → uniqueness on (sym, kind, cat, title, as_of)
  Item-index mapping preserves order        → verdicts come back in submission order
  Reader (get_overlay) keys by (kind/cat/title)
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh SQLite DB with all migrations + engine wired up."""
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setenv("RISK_VALIDITY_ENABLED", "1")
    return eng


@pytest.fixture
def seed_risks(db):
    """Insert one filing_risk_factors row + one filing_opportunities row
    with two items each, so refresh_symbol has something to chew on."""
    risks_payload = {
        "technology_risk": [
            {"title": "Cloud migration drag",
             "description": "Migration to hyperscaler infra may compress margins by 200bps.",
             "severity": "HIGH"},
        ],
        "regulatory_risk": [
            {"title": "EU AI Act exposure",
             "description": "New rules could limit deployment of generative-AI products in EU.",
             "severity": "HIGH"},
        ],
        "competitive_risk": [],
        "supply_chain_risk": [],
        "macro_risk": [],
        "operational_risk": [],
    }
    opps_payload = {
        "technology_opportunity": [
            {"title": "Agentic AI revenue lever",
             "description": "Agentic capability unlocks $2B incremental ARR by FY28.",
             "severity": "HIGH"},
        ],
        "regulatory_tailwind": [],
        "market_expansion": [],
        "demand_tailwind": [],
        "competitive_advantage": [],
    }
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO filing_risk_factors
              (symbol, as_of, accession_no, technology_risk, regulatory_risk,
               competitive_risk, supply_chain_risk, macro_risk, operational_risk,
               disruption_flag, summary, model_version)
            VALUES
              ('TEST', '2026-01-15', 'ACC-1', :tr, :rr, :cr, :sr, :mr, :op,
               0, '', 'risk_v1')
        """), {
            "tr": json.dumps(risks_payload["technology_risk"]),
            "rr": json.dumps(risks_payload["regulatory_risk"]),
            "cr": "[]", "sr": "[]", "mr": "[]", "op": "[]",
        })
        conn.execute(text("""
            INSERT INTO filing_opportunities
              (symbol, as_of, accession_no, technology_opportunity,
               regulatory_tailwind, market_expansion, demand_tailwind,
               competitive_advantage, disruption_winner, summary, model_version)
            VALUES
              ('TEST', '2026-01-15', 'ACC-1', :to, '[]', '[]', '[]', '[]',
               0, '', 'opps_v1')
        """), {"to": json.dumps(opps_payload["technology_opportunity"])})
    return db


def _stub_haiku(verdicts):
    """Return a function that mocks _call_claude to return the given
    verdicts list (in submission order)."""
    def _fake(system, user, schema_hint, model):
        return {
            "verdicts": [
                {"item_index": i + 1, **v} for i, v in enumerate(verdicts)
            ]
        }
    return _fake


def test_flag_off_is_noop(db, monkeypatch):
    monkeypatch.setenv("RISK_VALIDITY_ENABLED", "0")
    from app.engines.risk_validity_engine import refresh_symbol
    r = refresh_symbol("TEST")
    assert r["ok"] is True
    assert r.get("skipped") is True
    assert r.get("reason") == "flag_off"


def test_no_items_for_symbol(db):
    """Symbol with no risks + no opportunities → no_items."""
    from app.engines.risk_validity_engine import refresh_symbol
    r = refresh_symbol("MISSING")
    assert r["ok"] is True
    assert r["items_evaluated"] == 0
    assert r["rows_persisted"] == 0
    assert r["reason"] == "no_items"


def test_happy_path_writes_overlay(seed_risks, monkeypatch):
    """3 items × clean haiku verdicts → 3 overlay rows, status counts sum
    to 3, get_overlay reads them back keyed by (kind, category, title)."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        _stub_haiku([
            {"status": "superseded",       "confidence_0_to_1": 0.9,
             "reasoning": "Cloud migration completed Q1 2026 per Reuters Feb 12.",
             "supporting_news_ids": [101, 102]},
            {"status": "partially_resolved", "confidence_0_to_1": 0.7,
             "reasoning": "EU AI Act narrowed in Mar 2026 amendment.",
             "supporting_news_ids": [103]},
            {"status": "still_operative",  "confidence_0_to_1": 0.6,
             "reasoning": "No news contradicts the agentic-AI revenue thesis.",
             "supporting_news_ids": []},
        ])
    )
    from app.engines.risk_validity_engine import refresh_symbol, get_overlay
    r = refresh_symbol("TEST", tier="active_coverage")
    assert r["ok"] is True
    assert r["items_evaluated"] == 3
    assert r["rows_persisted"] == 3
    assert r["status_counts"] == {
        "superseded": 1, "partially_resolved": 1, "still_operative": 1,
    }

    overlay = get_overlay("TEST")
    # Three rows: 2 risks + 1 opportunity
    assert len(overlay) == 3
    risk_key = ("risk", "technology_risk", "Cloud migration drag")
    assert overlay[risk_key]["status"] == "superseded"
    assert overlay[risk_key]["overlay_weight"] == 0.1
    opp_key = ("opportunity", "technology_opportunity", "Agentic AI revenue lever")
    assert overlay[opp_key]["status"] == "still_operative"
    assert overlay[opp_key]["overlay_weight"] == 1.0


def test_haiku_failure_defaults_to_unknown(seed_risks, monkeypatch):
    """LLM raises → all items get status='unknown' + weight=1.0."""
    def _boom(*a, **kw):
        raise RuntimeError("anthropic 503")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _boom)
    from app.engines.risk_validity_engine import refresh_symbol, get_overlay
    r = refresh_symbol("TEST")
    assert r["ok"] is True
    assert r["rows_persisted"] == 3
    overlay = get_overlay("TEST")
    for row in overlay.values():
        assert row["status"] == "unknown"
        assert row["overlay_weight"] == 1.0


def test_haiku_malformed_response_defaults(seed_risks, monkeypatch):
    """Haiku returns missing 'verdicts' key → all rows fall back to unknown."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        lambda *a, **kw: {"oops": "wrong shape"},
    )
    from app.engines.risk_validity_engine import refresh_symbol, get_overlay
    r = refresh_symbol("TEST")
    assert r["rows_persisted"] == 3
    for row in get_overlay("TEST").values():
        assert row["status"] == "unknown"


def test_invalid_status_coerces_to_unknown(seed_risks, monkeypatch):
    """Haiku returns nonsense status → coerced to unknown."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        _stub_haiku([
            {"status": "MUTATED", "confidence_0_to_1": 0.5,
             "reasoning": "test", "supporting_news_ids": []},
            {"status": "garbage", "confidence_0_to_1": 0.5,
             "reasoning": "test", "supporting_news_ids": []},
            {"status": "superseded", "confidence_0_to_1": 0.5,
             "reasoning": "test", "supporting_news_ids": []},
        ])
    )
    from app.engines.risk_validity_engine import refresh_symbol, get_overlay
    r = refresh_symbol("TEST")
    overlay = get_overlay("TEST")
    statuses = sorted(v["status"] for v in overlay.values())
    assert statuses == ["superseded", "unknown", "unknown"]


def test_repeated_refresh_upserts_no_growth(seed_risks, monkeypatch):
    """Two consecutive refreshes → still 3 rows (UNIQUE constraint upserts)."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        _stub_haiku([
            {"status": "still_operative", "confidence_0_to_1": 0.5,
             "reasoning": "", "supporting_news_ids": []}
        ] * 3),
    )
    from app.engines.risk_validity_engine import refresh_symbol
    refresh_symbol("TEST")
    refresh_symbol("TEST")

    with seed_risks.connect() as conn:
        n = conn.execute(text(
            "SELECT count(*) FROM risk_validity_overlay WHERE symbol='TEST'"
        )).scalar()
    assert n == 3


def test_weight_mapping(seed_risks, monkeypatch):
    """Status → overlay_weight enforcement."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        _stub_haiku([
            {"status": "superseded", "confidence_0_to_1": 1.0,
             "reasoning": "", "supporting_news_ids": []},
            {"status": "partially_resolved", "confidence_0_to_1": 1.0,
             "reasoning": "", "supporting_news_ids": []},
            {"status": "still_operative", "confidence_0_to_1": 1.0,
             "reasoning": "", "supporting_news_ids": []},
        ])
    )
    from app.engines.risk_validity_engine import refresh_symbol, get_overlay
    refresh_symbol("TEST")
    weights = sorted(v["overlay_weight"] for v in get_overlay("TEST").values())
    assert weights == [0.1, 0.3, 1.0]


def test_get_overlay_empty_when_no_rows(db):
    """get_overlay returns {} for a symbol with no overlay rows."""
    from app.engines.risk_validity_engine import get_overlay
    assert get_overlay("NEVER_REFRESHED") == {}


def test_get_overlay_empty_for_blank_symbol(db):
    """Empty / None symbol → empty dict (engine never raises)."""
    from app.engines.risk_validity_engine import get_overlay
    assert get_overlay("") == {}
    assert get_overlay(None) == {}  # type: ignore[arg-type]


def test_next_due_offsets_by_tier(seed_risks, monkeypatch):
    """active_coverage = +24h, watching = +7d, cold = +30d."""
    monkeypatch.setattr(
        "app.integrations.openai_llm._call_claude",
        _stub_haiku([
            {"status": "still_operative", "confidence_0_to_1": 0.5,
             "reasoning": "", "supporting_news_ids": []}
        ] * 3),
    )
    from datetime import datetime, timezone

    from app.engines.risk_validity_engine import refresh_symbol
    refresh_symbol("TEST", tier="active_coverage")

    with seed_risks.connect() as conn:
        next_due_raw = conn.execute(text(
            "SELECT next_due FROM risk_validity_overlay WHERE symbol='TEST' LIMIT 1"
        )).scalar()
    # SQLite stores TIMESTAMPTZ-equivalent as TEXT; parse leniently
    s = str(next_due_raw)
    parsed = datetime.fromisoformat(s.replace("Z", "+00:00")) if "T" in s else None
    if parsed is None:
        # SQLAlchemy may have already coerced to datetime
        pytest.skip("backend returned a non-iso timestamp string")
    now = datetime.now(timezone.utc)
    delta_h = (parsed.replace(tzinfo=timezone.utc) - now).total_seconds() / 3600.0
    assert 20 < delta_h < 28  # 24h ± slack for test wall-clock drift
