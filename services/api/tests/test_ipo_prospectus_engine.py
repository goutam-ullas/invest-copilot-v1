"""Tests for IPO prospectus extraction engine."""
from __future__ import annotations

import json
import pytest
from datetime import datetime, timezone
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.ipo_prospectus_engine import (
    extract_s1_prospectus,
    get_latest_prospectus,
    get_unextracted_ipo_symbols,
    run_s1_extraction_batch,
    _html_to_text,
    _json_safe,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert_calendar(conn, symbol, ipo_date="2026-07-01", status="upcoming"):
    conn.execute(text("""
        INSERT INTO ipo_calendar (symbol, region, ipo_date, status, source, fetched_at)
        VALUES (:sym, 'us', :date, :status, 'test', :now)
    """), {
        "sym": symbol, "date": ipo_date, "status": status,
        "now": datetime.now(timezone.utc).isoformat(),
    })


def _insert_prospectus(conn, symbol, data=None):
    data = data or {}
    conn.execute(text("""
        INSERT INTO ipo_prospectus (
            symbol, region, filing_date, filing_url,
            business_description, risk_factors, use_of_proceeds,
            management_team, financials_summary, cap_table_summary,
            competitive_landscape, key_metrics, extracted_at
        ) VALUES (
            :sym, 'us', '2026-06-01', 'https://sec.gov/test',
            :biz, :risks, :proceeds,
            :mgmt, :fin, :cap,
            :comp, :metrics, :now
        )
    """), {
        "sym": symbol,
        "biz": data.get("business_description", "Test company"),
        "risks": json.dumps(data.get("risk_factors", [{"title": "Risk 1", "severity": "HIGH"}])),
        "proceeds": data.get("use_of_proceeds", "General corporate purposes"),
        "mgmt": json.dumps(data.get("management_team", [{"name": "CEO", "title": "CEO"}])),
        "fin": json.dumps(data.get("financials_summary", {"revenue_latest_fy": 100000000})),
        "cap": json.dumps(data.get("cap_table_summary", {"lockup_period_days": 180})),
        "comp": data.get("competitive_landscape", "Competes with X and Y"),
        "metrics": json.dumps(data.get("key_metrics", {"arr": "$50M"})),
        "now": datetime.now(timezone.utc).isoformat(),
    })


class TestHtmlToText:
    def test_strips_tags(self):
        html = "<p>Hello <b>world</b></p>"
        assert "Hello" in _html_to_text(html)
        assert "world" in _html_to_text(html)
        assert "<p>" not in _html_to_text(html)

    def test_strips_style_blocks(self):
        html = "<style>.foo{color:red}</style><p>Content</p>"
        result = _html_to_text(html)
        assert "color:red" not in result
        assert "Content" in result

    def test_strips_script_blocks(self):
        html = "<script>alert('hi')</script><p>Safe</p>"
        result = _html_to_text(html)
        assert "alert" not in result
        assert "Safe" in result

    def test_decodes_entities(self):
        html = "A &amp; B &lt; C &gt; D"
        result = _html_to_text(html)
        assert "A & B" in result


class TestJsonSafe:
    def test_dict(self):
        assert _json_safe({"a": 1}) == '{"a": 1}'

    def test_list(self):
        assert _json_safe([1, 2]) == "[1, 2]"

    def test_string(self):
        assert _json_safe("hello") == "hello"

    def test_none(self):
        assert _json_safe(None) is None


class TestExtractS1Prospectus:
    def test_disabled(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.IPO_ENGINE_ENABLED", False)
        result = extract_s1_prospectus("TEST")
        assert result["ok"] is False
        assert "disabled" in result["reason"]

    def test_no_s1_filing(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.IPO_ENGINE_ENABLED", True)

        def mock_fetch(*args, **kwargs):
            return []
        monkeypatch.setattr(
            "app.integrations.sec_gov.fetch_recent_filings_us", mock_fetch
        )
        result = extract_s1_prospectus("NOSEC")
        assert result["ok"] is False
        assert result["reason"] == "no_s1_filing"


class TestGetLatestProspectus:
    def test_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_prospectus(conn, "PRSP")
            conn.commit()

        result = get_latest_prospectus("PRSP")
        assert result is not None
        assert result["symbol"] == "PRSP"
        assert isinstance(result.get("risk_factors"), list)
        assert isinstance(result.get("financials_summary"), dict)

    def test_not_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        assert get_latest_prospectus("NOPE") is None


class TestGetUnextractedIpoSymbols:
    def test_finds_missing(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_calendar(conn, "HAS")
            _insert_calendar(conn, "MISS")
            _insert_prospectus(conn, "HAS")
            conn.commit()

        result = get_unextracted_ipo_symbols()
        assert "MISS" in result
        assert "HAS" not in result

    def test_excludes_withdrawn(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_calendar(conn, "GONE", status="withdrawn")
            conn.commit()

        result = get_unextracted_ipo_symbols()
        assert "GONE" not in result


class TestRunS1ExtractionBatch:
    def test_disabled(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.IPO_ENGINE_ENABLED", False)
        result = run_s1_extraction_batch()
        assert result["ok"] is True
        assert result["skipped"] is True

    def test_none_pending(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.ipo_prospectus_engine.IPO_ENGINE_ENABLED", True)
        result = run_s1_extraction_batch()
        assert result["ok"] is True
        assert result["count"] == 0
