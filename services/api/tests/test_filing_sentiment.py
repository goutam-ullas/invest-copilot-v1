# tests/test_filing_sentiment.py
"""Tests for filing sentiment NLP engine."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.filing_sentiment import (
    run_filing_sentiment,
    fetch_filing_sentiment,
    _analyze_filing_text,
    _get_latest_filing_text,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # company_docs is created by docloader, not by migrations — create it here
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                doc_type TEXT NOT NULL,
                section TEXT,
                title TEXT,
                source TEXT,
                source_url TEXT,
                published_at TEXT,
                ingested_at TEXT,
                doc_hash TEXT UNIQUE,
                chunk_index INTEGER DEFAULT 0,
                content TEXT,
                metadata_json TEXT,
                target_run_ts TEXT
            )
        """))
        conn.commit()
    return eng


def _seed_filing(eng, symbol: str = "AAPL", doc_type: str = "8-K",
                  content: str = "Apple reported record revenue of $94.9B, up 6% YoY..."):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO company_docs (symbol, doc_type, section, content, published_at, doc_hash)
            VALUES (:sym, :dt, 'FILING', :content, '2026-01-28', :hash)
        """), {"sym": symbol, "dt": doc_type, "content": content, "hash": f"{symbol}_{doc_type}_test"})
        conn.commit()


def _mock_llm_result():
    return {
        "management_tone": "confident",
        "guidance_direction": "raised",
        "forward_language_score": 65.0,
        "risk_language_score": 20.0,
        "key_themes": ["AI investment", "Services growth", "Margin expansion"],
        "sentiment_score": 0.72,
        "reasoning": "Management expressed strong confidence in AI-driven growth.",
    }


# --- Basic tests ---


class TestFilingSentiment:
    def test_disabled(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.FILING_SENTIMENT_ENABLED", False)
        result = run_filing_sentiment(["AAPL"])
        assert result["ok"] is True
        assert result.get("skipped") is True

    def test_empty_symbols(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.get_engine", lambda: db_engine)
        result = run_filing_sentiment([])
        assert result["ok"] is True
        assert result["count"] == 0

    def test_no_filings_available(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.get_engine", lambda: db_engine)
        result = run_filing_sentiment(["AAPL"])
        assert result["ok"] is True
        assert result["count"] == 0

    def test_get_latest_filing_text(self, db_engine):
        _seed_filing(db_engine, "AAPL", "8-K", "Q1 earnings: revenue grew 8% to $95B. " * 10)
        with db_engine.connect() as conn:
            content, doc_type = _get_latest_filing_text(conn, "AAPL")
        assert content is not None
        assert "revenue" in content
        assert doc_type == "8-K"

    def test_get_latest_filing_text_prefers_8k(self, db_engine):
        _seed_filing(db_engine, "MSFT", "10-K", "Annual report with extensive discussion of operations." * 5)
        _seed_filing(db_engine, "MSFT", "8-K", "Quarterly earnings beat expectations with revenue of $62B." * 5)
        with db_engine.connect() as conn:
            content, doc_type = _get_latest_filing_text(conn, "MSFT")
        assert doc_type == "8-K"

    def test_run_with_mock_llm(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.filing_sentiment._analyze_filing_text", lambda *a, **kw: _mock_llm_result())
        # Mock knowledge_base to avoid import issues
        monkeypatch.setattr("app.engines.filing_sentiment.upsert_knowledge",
                            lambda **kw: None,
                            raising=False)

        _seed_filing(db_engine, "AAPL", "8-K", "Apple posted record Q1 revenue of $94.9B. " * 20)
        result = run_filing_sentiment(["AAPL"])
        assert result["ok"] is True
        assert result["count"] == 1

    def test_fetch_after_run(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.filing_sentiment._analyze_filing_text", lambda *a, **kw: _mock_llm_result())
        monkeypatch.setattr("app.engines.filing_sentiment.upsert_knowledge",
                            lambda **kw: None,
                            raising=False)

        _seed_filing(db_engine, "AAPL", "8-K", "Apple revenue grew 8% to $94.9B in fiscal Q1. " * 20)
        run_filing_sentiment(["AAPL"])

        result = fetch_filing_sentiment("AAPL")
        assert result is not None
        assert result["management_tone"] == "confident"
        assert result["guidance_direction"] == "raised"
        assert result["sentiment_score"] == pytest.approx(0.72)
        assert "AI investment" in result["key_themes"]
        assert result["doc_type"] == "8-K"

    def test_fetch_missing_symbol(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.filing_sentiment.get_engine", lambda: db_engine)
        result = fetch_filing_sentiment("ZZZZ")
        assert result is None

    def test_short_text_skipped(self):
        """Filing text under 200 chars should return None from LLM analysis."""
        result = _analyze_filing_text("AAPL", "Short text.", "8-K")
        assert result is None

    def test_analyze_no_api_keys(self, monkeypatch):
        """No API keys → returns None gracefully."""
        monkeypatch.setattr("app.engines.filing_sentiment.settings",
                            type("S", (), {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "", "OPENAI_FALLBACK_MODEL": ""})())
        result = _analyze_filing_text("AAPL", "A" * 500, "8-K")
        assert result is None
