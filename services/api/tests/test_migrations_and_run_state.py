from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text

from app.migrations import runner
from app.workers import durable_jobs


def _sqlite_engine(tmp_path):
    db_file = tmp_path / "test.db"
    return create_engine(f"sqlite:///{db_file}", future=True, connect_args={"check_same_thread": False})


def test_run_migrations_is_idempotent(tmp_path, monkeypatch):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)

    first = runner.run_migrations(engine=eng)
    second = runner.run_migrations(engine=eng)

    assert "20260213_0001" in first
    assert len(first) >= 1
    assert second == []
    assert runner.has_table("analyst_config", engine=eng)
    assert runner.has_table("doc_ingestion_control", engine=eng)
    assert runner.has_table("engine_run_state", engine=eng)

    with eng.connect() as conn:
        row = conn.execute(text("SELECT enabled FROM doc_ingestion_control WHERE id=1")).first()
    assert row is not None


def test_run_state_transitions_with_retry(tmp_path, monkeypatch):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)

    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)

    q = durable_jobs.DurableJobQueue()
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("transient")
        return {"ok": True}

    state = q.submit(job_name="analyst.pipeline", fn=flaky, payload={"foo": "bar"}, max_attempts=2)

    deadline = time.time() + 3
    latest = state
    while time.time() < deadline:
        latest = q.get(state.run_id)
        if latest and latest.status in {"success", "error"}:
            break
        time.sleep(0.05)

    assert latest is not None
    assert latest.status == "success"
    assert latest.attempt_count == 2
    assert latest.max_attempts == 2
    assert latest.result_json == {"ok": True}


def test_timeout_guard_uses_run_duration_not_heartbeat(tmp_path, monkeypatch):
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)
    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)

    monkeypatch.setenv("DURABLE_RUN_MAX_MINUTES_PHASE1_SOURCES_REFRESH", "1")
    q = durable_jobs.DurableJobQueue()
    state = q.enqueue(job_name="phase1.sources.refresh", payload={"region": "us"}, max_attempts=1)
    q.mark_running(state.run_id, worker_id="test-worker")

    now = datetime.now(timezone.utc)
    old = (now - timedelta(minutes=5)).isoformat()
    now_iso = now.isoformat()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE engine_run_state
                SET created_at=:old_ts,
                    started_at=:old_ts,
                    updated_at=:now_ts,
                    last_heartbeat_at=:now_ts,
                    lease_expires_at=:now_ts
                WHERE run_id=:run_id
                """
            ),
            {"run_id": state.run_id, "old_ts": old, "now_ts": now_iso},
        )

    latest = q.get(state.run_id)
    assert latest is not None
    assert latest.status == "error"
    assert latest.last_error is not None
    assert "timeout_guard_exceeded_1m" in latest.last_error


def test_record_skipped_writes_terminal_row(tmp_path, monkeypatch):
    """Phase 7.17c: record_skipped inserts a terminal engine_run_state row."""
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)
    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)

    q = durable_jobs.DurableJobQueue()
    state = q.record_skipped(
        job_name="docloader.scheduled",
        reason="doc_ingestion_disabled",
    )

    assert state is not None
    assert state.status == "skipped"
    assert state.job_name == "docloader.scheduled"
    assert state.last_error == "doc_ingestion_disabled"

    # Terminal — finished_at must be populated so the dashboard picks a
    # real timestamp rather than "never".
    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT status, finished_at, last_error FROM engine_run_state "
                "WHERE run_id=:run_id"
            ),
            {"run_id": state.run_id},
        ).mappings().first()
    assert row is not None
    assert row["status"] == "skipped"
    assert row["finished_at"] is not None
    assert row["last_error"] == "doc_ingestion_disabled"
