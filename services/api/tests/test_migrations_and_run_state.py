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


# ---------------------------------------------------------------------------
# Phase 7.50 — auto-refund wallet debits on terminal failure
# ---------------------------------------------------------------------------

def test_mark_error_auto_refunds_wallet_on_terminal_failure(tmp_path, monkeypatch):
    """When a job exhausts retries, every wallet_debit_ref in its payload
    must be refunded automatically. Manual refund was the v1 behaviour;
    Phase 7.50 closes that gap so a user who triggers a stock analysis
    that the engine fails to complete gets their $5 back without support
    intervention."""
    from app.engines import wallet as wallet_mod

    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)
    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)
    monkeypatch.setattr(wallet_mod, "get_engine", lambda: eng)
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "1")

    USER = "u_refund_terminal"

    # Seed wallet with $20, then debit twice ($5 + $5) to simulate two
    # symbols charged before the job ran.
    wallet_mod.credit_wallet(USER, 2000, reason="topup", ref_type="stripe", ref_id="pi_seed")
    wallet_mod.debit_analysis_or_402(USER, ref_id="analysis:r1:NVDA")
    wallet_mod.debit_analysis_or_402(USER, ref_id="analysis:r1:AAPL")
    assert wallet_mod.get_balance_cents(USER) == 1000  # $20 - $5 - $5

    # Submit a job with the same payload shape `/analyst/deep-dive/run`
    # uses, with max_attempts=1 so first failure is terminal.
    q = durable_jobs.DurableJobQueue()

    def always_fails():
        raise RuntimeError("simulated permanent llm failure")

    state = q.submit(
        job_name="analyst.deep_dive",
        fn=always_fails,
        payload={
            "user_id": USER,
            "wallet_debit_refs": ["analysis:r1:NVDA", "analysis:r1:AAPL"],
        },
        max_attempts=1,
    )

    deadline = time.time() + 3
    latest = state
    while time.time() < deadline:
        latest = q.get(state.run_id)
        if latest and latest.status in {"success", "error"}:
            break
        time.sleep(0.05)

    assert latest is not None
    assert latest.status == "error", f"expected terminal error, got {latest.status}"

    # Both debits should now be refunded → balance back to $20.
    assert wallet_mod.get_balance_cents(USER) == 2000

    # Ledger should have two refund_error rows referencing the original ref_ids.
    ledger = wallet_mod.get_ledger(USER, limit=20)
    refund_rows = [e for e in ledger if e["reason"] == "refund_error"]
    refund_refs = {e["ref_id"] for e in refund_rows}
    assert refund_refs == {"analysis:r1:NVDA", "analysis:r1:AAPL"}


def test_mark_error_does_not_refund_on_non_terminal_attempts(tmp_path, monkeypatch):
    """If a job fails on attempt 1 but max_attempts=2, the run is requeued —
    no refund should fire (the next attempt might succeed, and the user
    should not be silently re-charged or double-refunded)."""
    from app.engines import wallet as wallet_mod

    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)
    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)
    monkeypatch.setattr(wallet_mod, "get_engine", lambda: eng)
    monkeypatch.setenv("WALLET_ENFORCEMENT_ENABLED", "1")

    USER = "u_refund_retry"

    wallet_mod.credit_wallet(USER, 1000, reason="topup", ref_type="stripe", ref_id="pi_retry")
    wallet_mod.debit_analysis_or_402(USER, ref_id="analysis:r2:MSFT")
    assert wallet_mod.get_balance_cents(USER) == 500

    q = durable_jobs.DurableJobQueue()
    attempts = {"n": 0}

    def fails_then_succeeds():
        attempts["n"] += 1
        if attempts["n"] < 2:
            raise RuntimeError("transient")
        return {"ok": True}

    state = q.submit(
        job_name="analyst.deep_dive",
        fn=fails_then_succeeds,
        payload={
            "user_id": USER,
            "wallet_debit_refs": ["analysis:r2:MSFT"],
        },
        max_attempts=2,
    )

    deadline = time.time() + 3
    latest = state
    while time.time() < deadline:
        latest = q.get(state.run_id)
        if latest and latest.status in {"success", "error"}:
            break
        time.sleep(0.05)

    # Final state: success on attempt 2; balance unchanged (still debited).
    assert latest is not None
    assert latest.status == "success"
    assert wallet_mod.get_balance_cents(USER) == 500  # debit stands

    # No refund_error ledger row should exist.
    ledger = wallet_mod.get_ledger(USER, limit=20)
    refund_rows = [e for e in ledger if e["reason"] == "refund_error"]
    assert refund_rows == [], f"unexpected refund on transient failure: {refund_rows}"


def test_mark_error_no_op_when_payload_lacks_debit_refs(tmp_path, monkeypatch):
    """Job failures without wallet_debit_refs in payload (e.g. the nightly
    cron, or any non-metered job) must not crash mark_error or attempt
    spurious refunds."""
    eng = _sqlite_engine(tmp_path)
    monkeypatch.setattr(runner, "get_engine", lambda: eng)
    runner.run_migrations(engine=eng)
    monkeypatch.setattr(durable_jobs, "get_engine", lambda: eng)

    q = durable_jobs.DurableJobQueue()

    def always_fails():
        raise RuntimeError("not metered")

    state = q.submit(
        job_name="docloader.scheduled",
        fn=always_fails,
        payload={"region": "us"},  # no wallet_debit_refs
        max_attempts=1,
    )

    deadline = time.time() + 3
    latest = state
    while time.time() < deadline:
        latest = q.get(state.run_id)
        if latest and latest.status in {"success", "error"}:
            break
        time.sleep(0.05)

    # Job terminates with error; no exception bubbles up from mark_error.
    assert latest is not None
    assert latest.status == "error"
