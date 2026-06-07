"""Options-flow sentiment scoring — graded bullish/bearish positioning signal."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect

from app.migrations.runner import run_migrations
from app.engines import options_flow_sentiment as ofs


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(ofs, "get_engine", lambda: eng)
    return eng


def _mock_flow(monkeypatch, payload):
    monkeypatch.setattr("app.data.market_data.fetch_options_flow_signal",
                        lambda symbol, region=None: payload)


def test_migration_creates_table(db_engine):
    assert "options_flow_sentiment_scores" in inspect(db_engine).get_table_names()


def test_empty_symbols(db_engine):
    assert ofs.run_options_flow_sentiment_signals([]) == {"ok": True, "count": 0}


def test_disabled_flag(db_engine, monkeypatch):
    monkeypatch.setattr(ofs, "OPTIONS_FLOW_SENTIMENT_ENABLED", False)
    r = ofs.run_options_flow_sentiment_signals(["AAA"])
    assert r["ok"] and r.get("skipped")


def test_bullish_flow(db_engine, monkeypatch):
    _mock_flow(monkeypatch, {"label": "bullish_flow", "confidence": 0.7,
                             "call_unusual_prem_usd": 3_000_000, "put_unusual_prem_usd": 200_000,
                             "unusual_contract_count": 8, "put_call_volume_ratio": 0.5})
    ofs.run_options_flow_sentiment_signals(["BULL"])
    s = ofs.fetch_options_flow_sentiment_signal("BULL")
    assert s and s["score"] > 25 and s["label"] == "bullish_flow"
    assert s["confidence"] > 0.5 and s["data_quality"] == "ok"


def test_bearish_flow(db_engine, monkeypatch):
    _mock_flow(monkeypatch, {"label": "bearish_flow", "confidence": 0.7,
                             "call_unusual_prem_usd": 200_000, "put_unusual_prem_usd": 3_000_000,
                             "unusual_contract_count": 8, "put_call_volume_ratio": 1.6})
    ofs.run_options_flow_sentiment_signals(["BEAR"])
    s = ofs.fetch_options_flow_sentiment_signal("BEAR")
    assert s and s["score"] < -25 and s["label"] == "bearish_flow"


def test_neutral_balanced(db_engine, monkeypatch):
    _mock_flow(monkeypatch, {"label": "neutral", "confidence": 0.45,
                             "call_unusual_prem_usd": 1_000_000, "put_unusual_prem_usd": 1_000_000,
                             "unusual_contract_count": 4, "put_call_volume_ratio": 1.0})
    ofs.run_options_flow_sentiment_signals(["NEU"])
    s = ofs.fetch_options_flow_sentiment_signal("NEU")
    assert s and -10 <= s["score"] <= 10 and s["label"] == "neutral"


def test_insufficient_data_persists_neutral(db_engine, monkeypatch):
    _mock_flow(monkeypatch, None)  # no options data
    ofs.run_options_flow_sentiment_signals(["NODATA"])
    s = ofs.fetch_options_flow_sentiment_signal("NODATA")
    assert s and s["data_quality"] == "insufficient" and s["score"] == 0.0 and s["label"] == "neutral"


def test_fetch_missing_returns_none(db_engine):
    assert ofs.fetch_options_flow_sentiment_signal("NOPE") is None
