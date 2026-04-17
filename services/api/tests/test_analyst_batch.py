"""Tests for analyst pipeline batching (G2/G5 launch gate fix)."""
from __future__ import annotations

import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# 1. symbols_override builds universe from explicit list
# ---------------------------------------------------------------------------
def test_symbols_override_builds_universe(db_engine, monkeypatch):
    """run_analyst_latest(symbols_override=["AAPL"]) should process only AAPL."""
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)

    calls = []

    # Stub out the heavy internals — we only care that universe is built correctly
    original_run = None

    def fake_run(user_id=None, region=None, symbols_override=None):
        # Verify symbols_override is passed through
        calls.append({"symbols_override": symbols_override})
        return {"ok": True, "skipped": True, "reason": "test_stub"}

    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest", fake_run)

    from app.workers.scheduler import _run_all_batches, ANALYST_BATCH_SIZE
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 25)

    # Mock _build_analyst_universe to return just ["AAPL"]
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: ["AAPL"])

    result = _run_all_batches()
    assert result["ok"] is True
    assert result["batches"] == 1
    assert result["completed"] == 1
    assert len(calls) == 1
    assert calls[0]["symbols_override"] == ["AAPL"]


# ---------------------------------------------------------------------------
# 2. symbols_override=None follows existing path (unchanged behavior)
# ---------------------------------------------------------------------------
def test_symbols_override_none_unchanged(db_engine, monkeypatch):
    """When ANALYST_BATCH_ENABLED=False, job_analyst uses old single-job path."""
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_ENABLED", False)

    submitted_jobs = []

    class FakeState:
        run_id = "test-123"
        status = "queued"

    def fake_submit(**kwargs):
        submitted_jobs.append(kwargs)
        return FakeState()

    monkeypatch.setattr("app.workers.scheduler.queue.submit", fake_submit)

    # Stub coverage manager
    monkeypatch.setattr(
        "app.engines.coverage_manager.get_all_active_coverage_symbols",
        lambda region="us": [],
    )

    from app.workers.scheduler import job_analyst
    result = job_analyst()
    assert result["ok"] is True
    assert len(submitted_jobs) == 1
    assert submitted_jobs[0]["job_name"] == "analyst.scheduled"


# ---------------------------------------------------------------------------
# 3. _build_analyst_universe prioritisation & dedup
# ---------------------------------------------------------------------------
def test_build_universe_prioritization(db_engine, monkeypatch):
    """Universe is Pro holdings + top N screener symbols, sorted & deduped."""
    # Patch at the source module so local import picks it up
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # screen_results isn't created by migrations — it's built by the
        # screener at runtime. Seed the minimal schema we need.
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                symbol TEXT, run_ts TEXT, score_total REAL
            )
        """))
        # Pro user with holdings (AAPL, MSFT)
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('u1', 'pro', 'active')"
        ))
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('AAPL', 'u1', 'a1'), ('MSFT', 'u1', 'a1')"
        ))
        # Top screener symbols (AAPL duplicate of holding, TSLA + NVDA new)
        conn.execute(text(
            "INSERT INTO screen_results (symbol, run_ts, score_total) "
            "VALUES ('AAPL', '2026-04-15', 95), "
            "       ('TSLA', '2026-04-15', 90), "
            "       ('NVDA', '2026-04-15', 85)"
        ))
        conn.commit()

    from app.workers.scheduler import _build_analyst_universe
    universe = _build_analyst_universe()
    # Union of Pro holdings (AAPL, MSFT) + screener top-N (AAPL, TSLA, NVDA), sorted
    assert universe == ["AAPL", "MSFT", "NVDA", "TSLA"]


# ---------------------------------------------------------------------------
# 4. Batching chunks correctly
# ---------------------------------------------------------------------------
def test_batching_chunks_correctly(monkeypatch):
    """55 symbols → 3 batches (25+25+5)."""
    symbols = [f"SYM{i:03d}" for i in range(55)]
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: symbols)
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 25)

    batch_sizes = []

    def fake_run(user_id=None, region=None, symbols_override=None):
        batch_sizes.append(len(symbols_override))
        return {"ok": True}

    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest", fake_run)

    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["batches"] == 3
    assert batch_sizes == [25, 25, 5]
    assert result["total_symbols"] == 55


# ---------------------------------------------------------------------------
# 5. ANALYST_BATCH_ENABLED flag routing
# ---------------------------------------------------------------------------
def test_batch_enabled_flag(monkeypatch):
    """ANALYST_BATCH_ENABLED=True → batched path; False → old path."""
    submitted_jobs = []

    class FakeState:
        run_id = "test-456"
        status = "queued"

    def fake_submit(**kwargs):
        submitted_jobs.append(kwargs)
        return FakeState()

    monkeypatch.setattr("app.workers.scheduler.queue.submit", fake_submit)
    monkeypatch.setattr(
        "app.engines.coverage_manager.get_all_active_coverage_symbols",
        lambda region="us": [],
    )

    from app.workers.scheduler import job_analyst

    # Batched path
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_ENABLED", True)
    submitted_jobs.clear()
    job_analyst()
    assert submitted_jobs[-1]["job_name"] == "analyst.batched"

    # Legacy path
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_ENABLED", False)
    submitted_jobs.clear()
    job_analyst()
    assert submitted_jobs[-1]["job_name"] == "analyst.scheduled"


# ---------------------------------------------------------------------------
# 6. Partial batch failure — earlier batches still succeed
# ---------------------------------------------------------------------------
def test_partial_batch_failure(monkeypatch):
    """If batch 2/3 fails, batches 1 and 3 still succeed; ok=False but completed=2."""
    symbols = [f"SYM{i:03d}" for i in range(15)]
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: symbols)
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 5)

    call_count = [0]

    def fake_run(user_id=None, region=None, symbols_override=None):
        call_count[0] += 1
        if call_count[0] == 2:
            return {"ok": False, "error": "simulated_failure"}
        return {"ok": True}

    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest", fake_run)

    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["ok"] is False  # overall failure due to batch 2
    assert result["batches"] == 3
    assert result["completed"] == 2
    assert result["failed"] == 1


# ---------------------------------------------------------------------------
# 7. analyst.batch* timeout resolves to 120 minutes
# ---------------------------------------------------------------------------
def test_batch_timeout_resolution():
    """analyst.batched job name should get 120-minute timeout."""
    from app.workers.durable_jobs import DurableJobQueue
    timeout = DurableJobQueue._timeout_minutes_for("analyst.batched")
    assert timeout == 120

    # Also matches analyst.batch prefix
    timeout2 = DurableJobQueue._timeout_minutes_for("analyst.batch.sub")
    assert timeout2 == 120


# ---------------------------------------------------------------------------
# 8. job_lead_analyst_new_eligible
# ---------------------------------------------------------------------------

def test_job_lead_analyst_new_eligible_calls_needing(monkeypatch):
    """job_lead_analyst_new_eligible should call get_symbols_needing_analysis and pass to run_analyst_latest."""
    calls = []

    monkeypatch.setattr(
        "app.engines.analysis_eligibility.get_symbols_needing_analysis",
        lambda region="us": ["AAPL", "MSFT"],
    )

    def fake_run(symbols_override=None, region=None, user_id=None):
        calls.append({"symbols": symbols_override, "user_id": user_id})
        return {"ok": True}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)

    from app.workers.scheduler import job_lead_analyst_new_eligible
    job_lead_analyst_new_eligible()

    assert len(calls) == 1
    assert calls[0]["symbols"] == ["AAPL", "MSFT"]
    assert calls[0]["user_id"] is None


def test_job_lead_analyst_new_eligible_respects_cap(monkeypatch):
    """Should cap symbols at NEW_ELIGIBLE_MAX_PER_RUN."""
    calls = []
    symbols_30 = [f"SYM{i:03d}" for i in range(30)]

    monkeypatch.setattr(
        "app.engines.analysis_eligibility.get_symbols_needing_analysis",
        lambda region="us": symbols_30,
    )
    monkeypatch.setenv("NEW_ELIGIBLE_MAX_PER_RUN", "5")

    def fake_run(symbols_override=None, region=None, user_id=None):
        calls.append({"symbols": symbols_override})
        return {"ok": True}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)

    from app.workers.scheduler import job_lead_analyst_new_eligible
    job_lead_analyst_new_eligible()

    assert len(calls) == 1
    assert len(calls[0]["symbols"]) == 5


def test_job_lead_analyst_new_eligible_no_symbols(monkeypatch):
    """When no symbols need analysis, run_analyst_latest should NOT be called."""
    calls = []

    monkeypatch.setattr(
        "app.engines.analysis_eligibility.get_symbols_needing_analysis",
        lambda region="us": [],
    )

    def fake_run(symbols_override=None, region=None, user_id=None):
        calls.append(True)
        return {"ok": True}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)

    from app.workers.scheduler import job_lead_analyst_new_eligible
    job_lead_analyst_new_eligible()

    assert len(calls) == 0
