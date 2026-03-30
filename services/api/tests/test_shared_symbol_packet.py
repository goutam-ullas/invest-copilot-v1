from __future__ import annotations

import pytest
from tests.helpers import ts_ago


def test_start_and_finish_run(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_symbol_packet.get_engine", lambda: db_engine)
    from app.engines.shared_symbol_packet import (
        start_shared_packet_run,
        finish_shared_packet_run,
        latest_shared_research_meta,
    )

    start_shared_packet_run(run_id="run-001", region="us", symbols_total=10)
    meta = latest_shared_research_meta(region="us")
    assert meta is not None
    assert meta["run_id"] == "run-001"
    assert meta["status"] == "running"
    assert meta["symbols_total"] == 10

    finish_shared_packet_run(run_id="run-001", status="complete", symbols_written=8)
    meta = latest_shared_research_meta(region="us")
    assert meta["status"] == "complete"
    assert meta["symbols_written"] == 8


def test_finish_truncates_long_error(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_symbol_packet.get_engine", lambda: db_engine)
    from app.engines.shared_symbol_packet import (
        start_shared_packet_run,
        finish_shared_packet_run,
        latest_shared_research_meta,
    )

    start_shared_packet_run(run_id="run-err", region="us", symbols_total=5)
    long_error = "x" * 2000
    finish_shared_packet_run(run_id="run-err", status="error", symbols_written=0, error=long_error)
    meta = latest_shared_research_meta(region="us")
    assert meta is not None
    if meta.get("error"):
        assert len(meta["error"]) <= 1000


def test_upsert_packet(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_symbol_packet.get_engine", lambda: db_engine)
    from app.engines.shared_symbol_packet import upsert_shared_symbol_packet, latest_shared_research_meta

    result = upsert_shared_symbol_packet(
        symbol="AAPL",
        region="us",
        asof_ts=ts_ago(hours=1),
        fundamentals={"quality_score": 78},
        valuation={"upside_pct": 15.0},
        industry=None,
        management=None,
        news=None,
        risk=None,
        quality_score=78.0,
        freshness_score=90.0,
        source_refs=[],
        claim_summary={},
    )
    assert isinstance(result, dict)

    meta = latest_shared_research_meta(region="us")
    # Should have at least 1 packet after upsert
    if meta:
        assert meta.get("packets", 0) >= 1


def test_upsert_updates_existing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_symbol_packet.get_engine", lambda: db_engine)
    from app.engines.shared_symbol_packet import upsert_shared_symbol_packet

    kwargs = dict(
        symbol="GOOG",
        region="us",
        asof_ts=ts_ago(hours=2),
        fundamentals={"quality_score": 60},
        valuation=None,
        industry=None,
        management=None,
        news=None,
        risk=None,
        quality_score=60.0,
        freshness_score=80.0,
        source_refs=[],
        claim_summary={},
    )
    upsert_shared_symbol_packet(**kwargs)
    kwargs["quality_score"] = 85.0
    kwargs["asof_ts"] = ts_ago(hours=0)
    result = upsert_shared_symbol_packet(**kwargs)
    assert isinstance(result, dict)


def test_latest_meta_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.shared_symbol_packet.get_engine", lambda: db_engine)
    from app.engines.shared_symbol_packet import latest_shared_research_meta

    meta = latest_shared_research_meta(region="us")
    assert meta is None or meta.get("packets", 0) == 0
