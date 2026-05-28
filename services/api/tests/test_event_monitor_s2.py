"""S2 tests — event_monitor daily-cap guard + single-symbol targeted_analyst.

Pre-S2 bugs that the tests defend against:
  1. _run_targeted_analyst called run_analyst_latest() which fans out across
     the WHOLE universe (full batch). The new implementation invokes the
     batch script via subprocess with `--symbols=X` so it actually targets
     a single symbol.
  2. event_monitor had no daily cap, so a market-wide event cluster (e.g.
     a CPI miss or earnings-day cluster) could fire many Opus runs in one
     session, blowing past budget. The cap defers events past the limit.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text


# ── _run_targeted_analyst single-symbol invocation ────────────────────


def test_run_targeted_analyst_returns_error_without_symbol(monkeypatch):
    from app.workers.durable_jobs import _run_targeted_analyst
    result = _run_targeted_analyst({})
    assert result["ok"] is False
    assert "symbol" in result["error"]


def test_run_targeted_analyst_invokes_batch_script_with_symbols_flag(monkeypatch, tmp_path):
    """The job MUST shell out to `scripts/run_lead_analyst_batch.py
    --symbols=X` — not call run_analyst_latest which does the full universe."""
    from app.workers import durable_jobs as dj

    # Pretend the batch script exists in cwd
    fake_script = tmp_path / "scripts" / "run_lead_analyst_batch.py"
    fake_script.parent.mkdir(parents=True)
    fake_script.write_text("# stub")
    monkeypatch.chdir(tmp_path)

    captured_cmd: list[str] = []

    class _CompletedProcessStub:
        returncode = 0
        stdout = "Manual override: 1 symbols\nSUMMARY\nTotal: 1 | OK: 1"
        stderr = ""

    def _fake_run(cmd, **kw):
        captured_cmd.extend(cmd)
        return _CompletedProcessStub()

    monkeypatch.setattr("subprocess.run", _fake_run)

    result = dj._run_targeted_analyst({"symbol": "AAPL"})

    assert result["ok"] is True
    assert result["symbol"] == "AAPL"
    # Must include the --symbols=AAPL flag, NOT a bare batch invocation
    assert any("--symbols=AAPL" in c for c in captured_cmd), captured_cmd
    # Symbol case-normalized to uppercase
    assert "--symbols=aapl" not in captured_cmd


def test_run_targeted_analyst_handles_subprocess_timeout(monkeypatch, tmp_path):
    from app.workers import durable_jobs as dj
    import subprocess as sp

    fake_script = tmp_path / "scripts" / "run_lead_analyst_batch.py"
    fake_script.parent.mkdir(parents=True)
    fake_script.write_text("# stub")
    monkeypatch.chdir(tmp_path)

    def _raise(*a, **kw):
        raise sp.TimeoutExpired(cmd=a[0] if a else [], timeout=900)

    monkeypatch.setattr("subprocess.run", _raise)
    result = dj._run_targeted_analyst({"symbol": "NVDA"})
    assert result["ok"] is False
    assert result["error"] == "subprocess_timeout"


# ── Daily-cap guard ────────────────────────────────────────────────────


@pytest.fixture
def db_with_market_events(tmp_path):
    """In-memory SQLite with the minimum schema event_monitor.handle_new_filing
    reads + writes."""
    eng = create_engine(f"sqlite:///{tmp_path/'em.db'}")
    with eng.begin() as c:
        c.execute(text("""
            CREATE TABLE market_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                region TEXT,
                event_type TEXT,
                event_date TEXT,
                event_data TEXT,
                processing_status TEXT,
                processing_run_id TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """))
        c.execute(text("""
            CREATE TABLE sec_filing_processed (
                accession_number TEXT PRIMARY KEY,
                symbol TEXT,
                processed_at TEXT
            )
        """))
    return eng


def test_handle_new_filing_skips_enqueue_when_at_cap(db_with_market_events, monkeypatch):
    """When today's already-queued count >= cap, new triggers MUST be
    persisted with status='deferred_daily_cap' and MUST NOT call queue.enqueue."""
    monkeypatch.setenv("REANALYSIS_MANUAL_GATE", "0")
    from app.workers import event_monitor as em

    # Seed 30 already-queued events for today
    eng = db_with_market_events
    today = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with eng.begin() as c:
        for i in range(30):
            c.execute(text("""
                INSERT INTO market_events
                  (symbol, region, event_type, event_date, event_data,
                   processing_status, processing_run_id, created_at, updated_at)
                VALUES (:s, 'us', '8k_material', :d, '{}', 'processing', 'run-x', :now, :now)
            """), {"s": f"SYM{i}", "d": today, "now": today})

    # The handler also tries to import queue — fail loudly if it's called.
    monkeypatch.setattr(em, "EVENT_MONITOR_MAX_DAILY_TRIGGERS", 30)
    enqueue_called = {"n": 0}
    class _FakeState:
        run_id = "should-not-be-set"
    def _enqueue(**kw):
        enqueue_called["n"] += 1
        return _FakeState()
    import app.workers.durable_jobs as dj
    monkeypatch.setattr(dj.queue, "enqueue", _enqueue)

    event = {
        "symbol": "AAPL",
        "accession_number": "0001-26-000099",
        "cik": "0000320193",
        "filed_at": today,
        "items": ["Item 1.01"],
        "form_type": "8-K",
    }
    with eng.connect() as conn:
        run_id = em.handle_new_filing(event, conn)
        conn.commit()
        # Inserted row should be 'deferred_daily_cap', and queue.enqueue not called
        row = conn.execute(text(
            "SELECT processing_status FROM market_events WHERE symbol = 'AAPL'"
        )).fetchone()
    assert run_id == ""
    assert enqueue_called["n"] == 0
    assert row is not None
    assert row[0] == "deferred_daily_cap"


def test_handle_new_filing_enqueues_when_below_cap(db_with_market_events, monkeypatch):
    monkeypatch.setenv("REANALYSIS_MANUAL_GATE", "0")
    from app.workers import event_monitor as em
    eng = db_with_market_events
    today = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    monkeypatch.setattr(em, "EVENT_MONITOR_MAX_DAILY_TRIGGERS", 30)
    class _FakeState:
        run_id = "queued-ok"
    enqueue_called = {"n": 0}
    def _enqueue(**kw):
        enqueue_called["n"] += 1
        return _FakeState()
    import app.workers.durable_jobs as dj
    monkeypatch.setattr(dj.queue, "enqueue", _enqueue)

    event = {
        "symbol": "NVDA",
        "accession_number": "0001-26-000088",
        "cik": "0001045810",
        "filed_at": today,
        "items": ["Item 1.01"],
        "form_type": "8-K",
    }
    with eng.connect() as conn:
        run_id = em.handle_new_filing(event, conn)
        conn.commit()
    assert run_id == "queued-ok"
    assert enqueue_called["n"] == 1


def test_handle_new_filing_routes_to_reanalysis_queue_when_gate_on(
    db_with_market_events, monkeypatch
):
    """When REANALYSIS_MANUAL_GATE is on (default in prod), targeted_analyst
    triggers MUST be routed to reanalysis_queue.enqueue_candidates instead
    of going straight to durable_jobs.queue.enqueue. The dashboard then
    surfaces them for human approval."""
    monkeypatch.setenv("REANALYSIS_MANUAL_GATE", "1")
    from app.workers import event_monitor as em

    monkeypatch.setattr(em, "EVENT_MONITOR_MAX_DAILY_TRIGGERS", 30)
    # Spy on both queues
    enqueue_called = {"n": 0}
    queue_enqueue_called = {"n": 0}
    def _capture_candidates(candidates, triggers, **kw):
        enqueue_called["n"] += 1
        return {"ok": True, "enqueued": len(candidates)}
    import app.engines.reanalysis_queue as rq
    monkeypatch.setattr(rq, "enqueue_candidates", _capture_candidates)
    import app.workers.durable_jobs as dj
    def _fail_if_called(**kw):
        queue_enqueue_called["n"] += 1
        class _S:
            run_id = "should-not-fire"
        return _S()
    monkeypatch.setattr(dj.queue, "enqueue", _fail_if_called)

    today = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    event = {
        "symbol": "AAPL",
        "accession_number": "0001-26-000111",
        "cik": "0000320193",
        "filed_at": today,
        "items": ["Item 1.01"],          # non-earnings = gated
        "form_type": "8-K",
    }
    with db_with_market_events.connect() as conn:
        run_id = em.handle_new_filing(event, conn)
        conn.commit()
        row = conn.execute(text(
            "SELECT processing_status FROM market_events WHERE symbol='AAPL'"
        )).fetchone()
    assert run_id == ""
    # Routed via dashboard queue, NOT via durable_jobs
    assert enqueue_called["n"] == 1
    assert queue_enqueue_called["n"] == 0
    assert row[0] == "pending_dashboard_approval"


def test_handle_new_filing_8k_earnings_bypasses_cap(db_with_market_events, monkeypatch):
    """earnings_review_job is cheap (no LLM in v1) so it must NOT be gated
    by the daily-cap counter (and also bypasses REANALYSIS_MANUAL_GATE
    because it doesn't trigger Opus)."""
    monkeypatch.setenv("REANALYSIS_MANUAL_GATE", "0")
    from app.workers import event_monitor as em
    eng = db_with_market_events
    today = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    # Fill the cap with non-earnings events
    with eng.begin() as c:
        for i in range(40):
            c.execute(text("""
                INSERT INTO market_events
                  (symbol, region, event_type, event_date, event_data,
                   processing_status, processing_run_id, created_at, updated_at)
                VALUES (:s, 'us', '8k_material', :d, '{}', 'processing', 'r', :now, :now)
            """), {"s": f"X{i}", "d": today, "now": today})

    monkeypatch.setattr(em, "EVENT_MONITOR_MAX_DAILY_TRIGGERS", 30)
    class _FakeState:
        run_id = "earnings-queued"
    enqueue_called = {"n": 0}
    def _enqueue(**kw):
        enqueue_called["n"] += 1
        return _FakeState()
    import app.workers.durable_jobs as dj
    monkeypatch.setattr(dj.queue, "enqueue", _enqueue)

    event = {
        "symbol": "AAPL",
        "accession_number": "0001-26-000050",
        "cik": "0000320193",
        "filed_at": today,
        "items": ["Item 2.02"],          # → classify_8k returns 8k_earnings
        "form_type": "8-K",
    }
    with eng.connect() as conn:
        run_id = em.handle_new_filing(event, conn)
        conn.commit()
    # Earnings DOES enqueue even though the cap is exceeded
    assert run_id == "earnings-queued"
    assert enqueue_called["n"] == 1
