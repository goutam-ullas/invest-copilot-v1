from __future__ import annotations

from datetime import datetime, timezone

from app.engines import analyst
from app.engines import advisor
from app.engines import screener
from app.engines import docloader


def test_write_research_delegates_to_persistence(monkeypatch):
    captured = {}

    def fake_write_research(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(analyst.analyst_persistence, "write_research", fake_write_research)

    now = datetime.now(timezone.utc)
    analyst._write_research(
        run_ts=now,
        screener_run_ts=now,
        symbol="TEST",
        name="Test Co",
        sector="Tech",
        region="us",
        view="POSITIVE",
        conviction=70,
        thesis="Good",
        risks="Risk",
        checklist_json={"k": "v"},
        evidence_ids=[1, 2],
        price_snapshot={"price": 100},
        target_range={"available": True},
        upside_pct=0.2,
        why_now="Catalyst",
        sources_used="company_docs+company_facts",
        model_version="analyst.py:test",
        insight="summary",
    )

    assert captured["symbol"] == "TEST"
    assert captured["region"] == "us"
    assert captured["view"] == "POSITIVE"
    assert captured["sources_used"] == "company_docs+company_facts"


def test_write_rankings_delegates_to_persistence(monkeypatch):
    captured = {}

    def fake_write_rankings(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(analyst.analyst_persistence, "write_rankings", fake_write_rankings)

    now = datetime.now(timezone.utc)
    rows = [
        analyst.AnalystRow(
            symbol="AAA",
            name="A",
            sector="Tech",
            score=91.2,
            view="POSITIVE",
            conviction=80,
            explanation_short="Strong setup",
            checklist={"x": 1},
            evidence_ids=[1],
            sources_used="company_docs+company_facts+llm",
        )
    ]

    analyst._write_rankings(
        run_ts=now,
        screener_run_ts=now,
        region="us",
        rows=rows,
        config_snapshot={"top_n": 1},
        price_snapshot_map={"AAA": {"price": 100}},
        target_range_map={"AAA": {"available": True}},
        upside_map={"AAA": 0.1},
        why_now_map={"AAA": "earnings"},
    )

    assert captured["region"] == "us"
    assert len(captured["rows"]) == 1
    assert captured["rows"][0].symbol == "AAA"
    assert captured["sources_used_default"] == analyst.SOURCES_USED_DEFAULT


def test_screener_math_delegation(monkeypatch):
    monkeypatch.setattr(screener.screener_math, "to_float", lambda v: 12.0)
    monkeypatch.setattr(screener.screener_math, "safe_div", lambda a, b: 3.0)
    monkeypatch.setattr(screener.screener_math, "risk_band", lambda v: "medium")
    assert screener._to_float("x") == 12.0
    assert screener._safe_div(1.0, 2.0) == 3.0
    assert screener._risk_band(0.3) == "medium"


def test_advisor_session_delegation(monkeypatch):
    monkeypatch.setattr(advisor.session_store, "load_advisor_session", lambda sid: ("S1", {"ok": True}))
    monkeypatch.setattr(advisor.session_store, "is_followup_question", lambda q: True)
    saved = {}
    monkeypatch.setattr(advisor.session_store, "save_advisor_session", lambda sid, state: saved.update({"sid": sid, "state": state}))

    sid, state = advisor._load_advisor_session(None)
    assert sid == "S1"
    assert state["ok"] is True
    assert advisor._is_followup_question("anything") is True

    advisor._save_advisor_session("S2", {"a": 1})
    assert saved == {"sid": "S2", "state": {"a": 1}}


def test_docloader_parsing_delegation(monkeypatch):
    monkeypatch.setattr(docloader.docloader_parsing, "safe_float", lambda v: 1.23)
    monkeypatch.setattr(docloader.docloader_parsing, "looks_like_prose", lambda s: True)
    monkeypatch.setattr(
        docloader.docloader_parsing,
        "extract_text_from_html",
        lambda html, parser, max_content_chars, strip_nuls: "parsed",
    )

    assert docloader._safe_float("x") == 1.23
    assert docloader._looks_like_prose("abc") is True
    assert docloader.extract_text_from_html("<html/>") == "parsed"
