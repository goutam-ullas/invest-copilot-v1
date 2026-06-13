"""Progress self-heal — a run whose verdict already landed must not report
'stuck' (worker-restart orphan case)."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import analyst_progress as ap


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'prog.db'}")
    run_migrations(engine=eng)
    # analyst_research isn't created by the migration runner (bootstrapped
    # elsewhere in prod); create a minimal one so the reconcile query resolves.
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, region TEXT, "
            "run_ts TEXT, model_version TEXT, view TEXT, conviction INTEGER, "
            "thesis_json TEXT, created_at TEXT)"
        ))
    return eng


def _verdict(eng, symbol, created_at_iso):
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO analyst_research (symbol, region, run_ts, model_version, "
            "view, conviction, created_at) "
            "VALUES (:s, 'us', :ts, 'lead_analyst:v1', 'NEGATIVE', 50, :ca)"
        ), {"s": symbol, "ts": created_at_iso, "ca": created_at_iso})


def _started_at(eng, run_id):
    with eng.connect() as c:
        return c.execute(text(
            "SELECT started_at FROM analyst_run_progress WHERE run_id = :r"
        ), {"r": run_id}).scalar()


def test_reconciles_to_complete_when_verdict_landed(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: db_engine)
    ap.start_run("rid-1", "LLY", "u")
    started = _started_at(db_engine, "rid-1")
    _verdict(db_engine, "LLY", (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
    assert ap.reconcile_progress("rid-1", "LLY", "queued", started) == "complete"
    # persisted + reflected by get_progress (the per-symbol poll the UI hits)
    assert ap.get_progress("rid-1")["status"] == "complete"


def test_no_reconcile_without_verdict(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: db_engine)
    ap.start_run("rid-2", "MMM", "u")
    started = _started_at(db_engine, "rid-2")
    assert ap.reconcile_progress("rid-2", "MMM", "queued", started) == "queued"
    assert ap.get_progress("rid-2")["status"] == "queued"  # genuinely in-flight


def test_prior_verdict_before_start_does_not_reconcile(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: db_engine)
    _verdict(db_engine, "AAA", (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat())
    ap.start_run("rid-3", "AAA", "u")
    started = _started_at(db_engine, "rid-3")
    # a stale verdict from BEFORE the run started is not this run's result
    assert ap.reconcile_progress("rid-3", "AAA", "queued", started) == "queued"


def test_stale_sweep_finalizes_orphans(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: db_engine)
    old = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    with db_engine.begin() as c:
        c.execute(text(
            "INSERT INTO analyst_run_progress (run_id, symbol, user_id, status, started_at, updated_at) "
            "VALUES ('rid-s', 'XYZ', 'u', 'queued', :t, :t)"
        ), {"t": old})
    _verdict(db_engine, "XYZ", (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat())
    res = ap.reconcile_stale_progress(max_age_minutes=20)
    assert res["ok"] and res["completed"] >= 1
    assert ap.get_progress("rid-s")["status"] == "complete"
