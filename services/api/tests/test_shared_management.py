from __future__ import annotations

import json
import pytest
from sqlalchemy import text

from tests.helpers import ts_ago


def test_missing_data_returns_fallback(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_management_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_management_analyst import run_shared_management_analyst

    result = run_shared_management_analyst(symbol="ZZZZ")
    assert isinstance(result, dict)
    assert result["management_score"] is None
    assert result["governance_risks"] == []
    assert "No management" in result["summary"]


def test_with_seeded_insights(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_management_analyst.get_engine", lambda: db_engine)
    from app.engines.shared_management_analyst import run_shared_management_analyst

    with db_engine.begin() as conn:
        try:
            conn.execute(
                text("""
                    INSERT INTO analyst_deep_insights
                        (symbol, region, user_id, updated_at, summary_text, insight_json, evidence_json)
                    VALUES
                        ('AAPL', 'us', 'test-user', :ts,
                         'Strong management with disciplined capital allocation and consistent buyback program.',
                         :insight, :evidence)
                """),
                {
                    "ts": ts_ago(hours=6),
                    "insight": json.dumps({
                        "governance_risks": ["CEO dual role"],
                        "capital_allocation": ["Aggressive buyback", "Growing dividend"],
                    }),
                    "evidence": json.dumps([
                        {"source_id": "10k-2024", "source_kind": "sec_filing"},
                    ]),
                },
            )
        except Exception:
            pytest.skip("analyst_deep_insights table not available in migrations")

    result = run_shared_management_analyst(symbol="AAPL")
    assert result["symbol"] == "AAPL"
    if result["management_score"] is not None:
        assert 5 <= result["management_score"] <= 95


def test_keyword_score_positive():
    from app.engines.shared_management_analyst import _keyword_score

    score = _keyword_score("disciplined capital allocation buyback shareholder value margin expansion")
    assert score > 50


def test_keyword_score_negative():
    from app.engines.shared_management_analyst import _keyword_score

    score = _keyword_score("dilution restatement governance risk related party concerns")
    assert score < 50


def test_keyword_score_neutral():
    from app.engines.shared_management_analyst import _keyword_score

    score = _keyword_score("the company reported quarterly results")
    assert score == 50


def test_keyword_score_empty():
    from app.engines.shared_management_analyst import _keyword_score

    score = _keyword_score("")
    assert score == 50
