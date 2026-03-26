"""Tests for Phase 5A: Catalyst Engine."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.catalyst_engine import (
    extract_catalysts_from_filing,
    assess_thesis_relevance,
    run_catalyst_extraction,
    get_upcoming_catalysts,
    mark_catalyst_outcome,
    _persist_catalysts,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_company_doc(db_engine, symbol: str, content: str = "") -> None:
    """Insert a 10-K doc into company_docs for testing."""
    with db_engine.connect() as conn:
        conn.execute(
            text("""
                INSERT INTO company_docs (symbol, doc_type, content, published_at, metadata_json)
                VALUES (:sym, '10-K', :content, '2026-01-01', '{}')
            """),
            {"sym": symbol, "content": content},
        )
        conn.commit()


def _seed_catalyst(db_engine, symbol: str, user_id: str | None = None,
                   status: str = "upcoming", expected_date: str | None = "2026-06-30") -> int:
    """Insert a catalyst row into catalyst_calendar and return its id."""
    with db_engine.connect() as conn:
        conn.execute(
            text("""
                INSERT INTO catalyst_calendar
                  (symbol, user_id, region, event_type, expected_date, date_confidence,
                   description, thesis_relevance, source, status)
                VALUES
                  (:sym, :uid, 'us', 'product_launch', :expected_date, 'estimated',
                   'Test product launch event', 'high', 'filing_extraction', :status)
            """),
            {"sym": symbol, "uid": user_id, "expected_date": expected_date, "status": status},
        )
        conn.commit()
        row = conn.execute(
            text("SELECT id FROM catalyst_calendar WHERE symbol = :sym ORDER BY id DESC LIMIT 1"),
            {"sym": symbol},
        ).fetchone()
    return int(row[0])


# ---------------------------------------------------------------------------
# Test 1: extract_catalysts_mock_llm — mock LLM returns valid JSON
# ---------------------------------------------------------------------------

def test_extract_catalysts_mock_llm(monkeypatch):
    mock_response = {
        "catalysts": [
            {
                "event_type": "product_launch",
                "expected_date": "2026-Q3",
                "date_confidence": "estimated",
                "description": "Launch of next-gen AI product with new features",
                "thesis_relevance": "high",
            },
            {
                "event_type": "regulatory_decision",
                "expected_date": "2026-09-15",
                "date_confidence": "confirmed",
                "description": "FDA decision on drug approval",
                "thesis_relevance": "medium",
            },
        ]
    }

    monkeypatch.setattr(
        "app.engines.catalyst_engine.call_openai_json",
        lambda system, user, schema: mock_response,
    )

    result = extract_catalysts_from_filing("AAPL", "Some filing text about product launches.")

    assert isinstance(result, list)
    assert len(result) == 2
    assert result[0]["event_type"] == "product_launch"
    assert result[0]["expected_date"] == "2026-Q3"
    assert result[0]["date_confidence"] == "estimated"
    assert result[0]["thesis_relevance"] == "high"
    assert result[1]["event_type"] == "regulatory_decision"
    assert result[1]["date_confidence"] == "confirmed"


# ---------------------------------------------------------------------------
# Test 2: extract_catalysts_llm_failure — malformed JSON → empty list, no crash
# ---------------------------------------------------------------------------

def test_extract_catalysts_llm_failure(monkeypatch):
    from app.engines.catalyst_engine import LLMError

    def _raise_llm_error(system, user, schema):
        raise LLMError("OpenAI timeout")

    monkeypatch.setattr("app.engines.catalyst_engine.call_openai_json", _raise_llm_error)

    result = extract_catalysts_from_filing("MSFT", "Some filing text.")
    assert result == []


def test_extract_catalysts_non_dict_llm_response(monkeypatch):
    monkeypatch.setattr(
        "app.engines.catalyst_engine.call_openai_json",
        lambda system, user, schema: "not a dict",
    )
    result = extract_catalysts_from_filing("TSLA", "Some text.")
    assert result == []


# ---------------------------------------------------------------------------
# Test 3: assess_thesis_relevance_no_thesis — None thesis → ('medium', ...)
# ---------------------------------------------------------------------------

def test_assess_thesis_relevance_no_thesis():
    relevance, reason = assess_thesis_relevance("Product launch of new AI chip", None)
    assert relevance == "medium"
    assert "no_thesis_available" in reason


# ---------------------------------------------------------------------------
# Test 4: assess_thesis_relevance_keyword_match — overlaps monitoring signal → 'high'
# ---------------------------------------------------------------------------

def test_assess_thesis_relevance_keyword_match():
    thesis_json = {
        "thesis_statement": "Company is a semiconductor leader.",
        "bull_case": {"narrative": "AI chip demand grows.", "key_assumptions": [], "probability": 0.4},
        "base_case": {"narrative": "Steady revenue.", "key_assumptions": [], "probability": 0.45},
        "bear_case": {"narrative": "Competition risk.", "key_assumptions": [], "probability": 0.15},
        "thesis_breakers": ["revenue decline below 10%"],
        "monitoring_signals": ["semiconductor chip launch revenue", "AI chip market share gains"],
        "key_risks": ["competition from AMD"],
    }

    # Description overlaps with monitoring signal: "semiconductor chip launch revenue"
    relevance, reason = assess_thesis_relevance(
        "Launch of new semiconductor chip expected to drive revenue growth", thesis_json
    )
    assert relevance == "high"
    assert "monitoring signal" in reason


def test_assess_thesis_relevance_low_match():
    thesis_json = {
        "thesis_statement": "Leader in cloud storage.",
        "bull_case": {"narrative": "Cloud revenue grows.", "key_assumptions": [], "probability": 0.4},
        "base_case": {"narrative": "Steady growth.", "key_assumptions": [], "probability": 0.45},
        "bear_case": {"narrative": "Market risk.", "key_assumptions": [], "probability": 0.15},
        "thesis_breakers": ["cloud revenue drops below 5%"],
        "monitoring_signals": ["cloud storage annual growth rate"],
        "key_risks": ["AWS competition"],
    }
    # Unrelated event
    relevance, reason = assess_thesis_relevance(
        "CEO retirement announcement with succession plan", thesis_json
    )
    assert relevance in ("low", "medium")


# ---------------------------------------------------------------------------
# Test 5: run_extraction_no_filing — no company_docs → ok=True, catalysts_extracted=0
# ---------------------------------------------------------------------------

def test_run_extraction_no_filing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    # No company_docs seeded for AAPL
    result = run_catalyst_extraction(["AAPL"], region="us")
    assert result["ok"] is True
    assert result.get("catalysts_extracted", 0) == 0


def test_run_extraction_empty_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    result = run_catalyst_extraction([], region="us")
    assert result["ok"] is True
    assert result["count"] == 0
    assert result["catalysts_extracted"] == 0


# ---------------------------------------------------------------------------
# Test 6: get_upcoming_catalysts_empty — no data → empty list
# ---------------------------------------------------------------------------

def test_get_upcoming_catalysts_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    result = get_upcoming_catalysts(symbol="AAPL", days=90, region="us")
    assert result == []


def test_get_upcoming_catalysts_returns_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    _seed_catalyst(db_engine, "AAPL", expected_date="2026-06-30")
    result = get_upcoming_catalysts(symbol="AAPL", days=365, region="us")
    assert len(result) >= 1
    assert result[0]["symbol"] == "AAPL"
    assert result[0]["status"] == "upcoming"


def test_get_upcoming_catalysts_ordering(db_engine, monkeypatch):
    """High relevance catalysts appear before medium ones."""
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Insert medium first, then high
        conn.execute(text("""
            INSERT INTO catalyst_calendar
              (symbol, region, event_type, expected_date, description, thesis_relevance, source, status)
            VALUES ('GOOG', 'us', 'earnings', '2026-07-15', 'Q2 earnings', 'medium', 'filing_extraction', 'upcoming')
        """))
        conn.execute(text("""
            INSERT INTO catalyst_calendar
              (symbol, region, event_type, expected_date, description, thesis_relevance, source, status)
            VALUES ('GOOG', 'us', 'product_launch', '2026-09-01', 'AI product', 'high', 'filing_extraction', 'upcoming')
        """))
        conn.commit()

    result = get_upcoming_catalysts(symbol="GOOG", days=365, region="us")
    assert len(result) >= 2
    assert result[0]["thesis_relevance"] == "high"
    assert result[1]["thesis_relevance"] == "medium"


# ---------------------------------------------------------------------------
# Test 7: mark_catalyst_outcome — seed catalyst → mark as triggered
# ---------------------------------------------------------------------------

def test_mark_catalyst_outcome(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    catalyst_id = _seed_catalyst(db_engine, "NVDA")

    with db_engine.connect() as conn:
        result = mark_catalyst_outcome(catalyst_id, "Product launched successfully — beat estimates", conn)
        conn.commit()

    assert result["ok"] is True

    with db_engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, outcome FROM catalyst_calendar WHERE id = :cid"),
            {"cid": catalyst_id},
        ).fetchone()

    assert row is not None
    assert row[0] == "triggered"
    assert "beat estimates" in row[1]


# ---------------------------------------------------------------------------
# Additional: disabled feature returns skipped
# ---------------------------------------------------------------------------

def test_run_extraction_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.catalyst_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.catalyst_engine.CATALYST_ENGINE_ENABLED", False)
    result = run_catalyst_extraction(["AAPL"], region="us")
    assert result.get("skipped") is True
    assert result["ok"] is True
