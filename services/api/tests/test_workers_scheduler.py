"""Tests for workers/scheduler.py — job functions, universe building, batch orchestration."""
from __future__ import annotations

import pytest
from unittest.mock import MagicMock
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# job_screener
# ---------------------------------------------------------------------------

def test_job_screener_calls_hybrid_screener(monkeypatch):
    """job_screener should call run_hybrid_screener_configurable."""
    calls = []
    monkeypatch.setattr(
        "app.workers.scheduler.run_hybrid_screener_configurable",
        lambda user_id=None: calls.append(user_id) or {"ok": True},
    )
    from app.workers.scheduler import job_screener
    job_screener()
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# job_doc_loader
# ---------------------------------------------------------------------------

def test_job_doc_loader_disabled(monkeypatch):
    """When doc ingestion is disabled, should skip."""
    monkeypatch.setattr("app.workers.scheduler.get_doc_ingestion_enabled", lambda: False)
    from app.workers.scheduler import job_doc_loader
    result = job_doc_loader()
    assert result.get("skipped") is True


def test_job_doc_loader_enabled(monkeypatch):
    """When doc ingestion is enabled, should submit to queue."""
    monkeypatch.setattr("app.workers.scheduler.get_doc_ingestion_enabled", lambda: True)

    class FakeState:
        run_id = "test-123"
        status = "queued"

    monkeypatch.setattr("app.workers.scheduler.queue.submit",
                        lambda **kw: FakeState())
    from app.workers.scheduler import job_doc_loader
    result = job_doc_loader()
    assert result["ok"] is True
    assert result["queued"] is True


# ---------------------------------------------------------------------------
# _build_analyst_universe
# ---------------------------------------------------------------------------

def test_build_analyst_universe_from_eligibility(db_engine, monkeypatch):
    """Should build universe from analysis_eligibility module."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('u1', 'pro', 'active')"
        ))
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('AAPL', 'u1', 'a1'), ('MSFT', 'u1', 'a1')"
        ))
        conn.commit()

    from app.workers.scheduler import _build_analyst_universe
    universe = _build_analyst_universe()
    assert "AAPL" in universe
    assert "MSFT" in universe
    assert universe == sorted(universe)  # Should be sorted


def test_build_analyst_universe_fallback_on_error(db_engine, monkeypatch):
    """If eligibility fails, should fall back to basic holdings query."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    # Make eligibility raise
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.get_analysis_eligible_symbols",
        lambda region="us": (_ for _ in ()).throw(RuntimeError("boom")),
    )

    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO portfolio_positions (symbol, user_id, account_id) "
            "VALUES ('TSLA', 'u1', 'a1')"
        ))
        conn.commit()

    from app.workers.scheduler import _build_analyst_universe
    universe = _build_analyst_universe()
    assert "TSLA" in universe


def test_build_analyst_universe_empty(db_engine, monkeypatch):
    """Empty DB should return empty list."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    from app.workers.scheduler import _build_analyst_universe
    universe = _build_analyst_universe()
    assert universe == []


# ---------------------------------------------------------------------------
# _run_all_batches
# ---------------------------------------------------------------------------

def test_run_all_batches_empty_universe(monkeypatch):
    """Empty universe should return ok with 0 batches."""
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: [])
    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["ok"] is True
    assert result["batches"] == 0
    assert result["total_symbols"] == 0


def test_run_all_batches_processes_chunks(monkeypatch):
    """Should split universe into chunks of ANALYST_BATCH_SIZE."""
    symbols = [f"SYM{i:03d}" for i in range(12)]
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: symbols)
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 5)

    batch_sizes = []

    def fake_run(user_id=None, symbols_override=None, **kw):
        batch_sizes.append(len(symbols_override))
        return {"ok": True}

    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest", fake_run)

    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["ok"] is True
    assert result["batches"] == 3  # 5 + 5 + 2
    assert batch_sizes == [5, 5, 2]
    assert result["total_symbols"] == 12


def test_run_all_batches_handles_batch_failure(monkeypatch):
    """Failed batch should be counted but not stop other batches."""
    symbols = [f"SYM{i}" for i in range(10)]
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: symbols)
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 5)

    call_count = [0]

    def fake_run(user_id=None, symbols_override=None, **kw):
        call_count[0] += 1
        if call_count[0] == 1:
            return {"ok": False, "error": "boom"}
        return {"ok": True}

    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest", fake_run)

    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["ok"] is False  # Overall failure
    assert result["completed"] == 1
    assert result["failed"] == 1
    assert result["batches"] == 2


def test_run_all_batches_handles_exception(monkeypatch):
    """Exception in batch should be caught and counted as failed."""
    monkeypatch.setattr("app.workers.scheduler._build_analyst_universe", lambda: ["SYM1"])
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_SIZE", 5)
    monkeypatch.setattr("app.workers.scheduler.run_analyst_latest",
                        lambda **kw: (_ for _ in ()).throw(RuntimeError("crash")))

    from app.workers.scheduler import _run_all_batches
    result = _run_all_batches()
    assert result["ok"] is False
    assert result["failed"] == 1


# ---------------------------------------------------------------------------
# job_analyst routing
# ---------------------------------------------------------------------------

def test_job_analyst_batch_path(monkeypatch):
    """ANALYST_BATCH_ENABLED=True should use batched path."""
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_ENABLED", True)

    class FakeState:
        run_id = "batch-1"
        status = "queued"

    submitted = []
    monkeypatch.setattr("app.workers.scheduler.queue.submit",
                        lambda **kw: (submitted.append(kw), FakeState())[-1])
    monkeypatch.setattr("app.engines.coverage_manager.get_all_active_coverage_symbols",
                        lambda region="us": [])

    from app.workers.scheduler import job_analyst
    result = job_analyst()
    assert result["ok"] is True
    assert submitted[-1]["job_name"] == "analyst.batched"


def test_job_analyst_legacy_path(monkeypatch):
    """ANALYST_BATCH_ENABLED=False should use legacy single-job path."""
    monkeypatch.setattr("app.workers.scheduler.ANALYST_BATCH_ENABLED", False)

    class FakeState:
        run_id = "legacy-1"
        status = "queued"

    submitted = []
    monkeypatch.setattr("app.workers.scheduler.queue.submit",
                        lambda **kw: (submitted.append(kw), FakeState())[-1])
    monkeypatch.setattr("app.engines.coverage_manager.get_all_active_coverage_symbols",
                        lambda region="us": [])

    from app.workers.scheduler import job_analyst
    result = job_analyst()
    assert result["ok"] is True
    assert submitted[-1]["job_name"] == "analyst.scheduled"


# ---------------------------------------------------------------------------
# job_consensus_refresh
# ---------------------------------------------------------------------------

def test_job_consensus_refresh_uses_priority_symbols(monkeypatch):
    """Should use hot + warm symbols for consensus refresh."""
    calls = []
    monkeypatch.setattr("app.engines.symbol_priority.get_hot_symbols",
                        lambda region="us": ["AAPL", "MSFT"])
    monkeypatch.setattr("app.engines.symbol_priority.get_warm_symbols",
                        lambda region="us": ["TSLA"])
    monkeypatch.setattr("app.engines.consensus_engine.run_consensus_refresh",
                        lambda symbols=None, region="us": calls.append(symbols) or {"ok": True})

    from app.workers.scheduler import job_consensus_refresh
    job_consensus_refresh()
    assert len(calls) == 1
    assert "AAPL" in calls[0]
    assert "TSLA" in calls[0]


# ---------------------------------------------------------------------------
# job_event_driven_reanalysis
# ---------------------------------------------------------------------------

def test_job_event_driven_reanalysis_no_candidates(monkeypatch):
    """With no candidates, should not call run_analyst_latest."""
    analyst_calls = []
    monkeypatch.setattr("app.engines.reanalysis_triggers.detect_reanalysis_candidates",
                        lambda region="us": {"ok": True, "candidates": [], "triggers": {}})
    monkeypatch.setattr("app.engines.analyst.run_analyst_latest",
                        lambda **kw: analyst_calls.append(kw) or {"ok": True})

    from app.workers.scheduler import job_event_driven_reanalysis
    job_event_driven_reanalysis()
    assert len(analyst_calls) == 0


def test_job_event_driven_reanalysis_with_candidates(monkeypatch):
    """With candidates, should call run_analyst_latest in batches."""
    analyst_calls = []
    monkeypatch.setattr("app.engines.reanalysis_triggers.detect_reanalysis_candidates",
                        lambda region="us": {
                            "ok": True,
                            "candidates": ["AAPL", "MSFT"],
                            "triggers": {"earnings": ["AAPL"], "price_move": ["MSFT"]},
                        })

    def fake_run(**kw):
        analyst_calls.append(kw)
        return {"ok": True, "processed": len(kw.get("symbols_override", []))}

    monkeypatch.setattr("app.engines.analyst.run_analyst_latest", fake_run)
    monkeypatch.setattr("app.engines.symbol_priority.mark_refreshed", lambda *a, **kw: None)

    from app.workers.scheduler import job_event_driven_reanalysis
    job_event_driven_reanalysis()
    assert len(analyst_calls) >= 1
    # All candidates should be processed
    all_symbols = []
    for call in analyst_calls:
        all_symbols.extend(call.get("symbols_override", []))
    assert "AAPL" in all_symbols
    assert "MSFT" in all_symbols


# ---------------------------------------------------------------------------
# job_lead_analyst_new_eligible
# ---------------------------------------------------------------------------

def test_job_lead_analyst_new_eligible_processes_batch(monkeypatch):
    """Should process net-new eligible symbols up to cap."""
    calls = []
    monkeypatch.setattr("app.engines.analysis_eligibility.get_symbols_needing_analysis",
                        lambda region="us": ["A", "B", "C"])
    monkeypatch.setattr("app.engines.analyst.run_analyst_latest",
                        lambda **kw: calls.append(kw) or {"ok": True})

    from app.workers.scheduler import job_lead_analyst_new_eligible
    job_lead_analyst_new_eligible()
    assert len(calls) == 1
    assert calls[0]["symbols_override"] == ["A", "B", "C"]
    assert calls[0]["user_id"] is None


# ---------------------------------------------------------------------------
# job_lead_analyst_calibration
# ---------------------------------------------------------------------------

def test_job_lead_analyst_calibration_calls_update(monkeypatch):
    """Should call run_calibration_update."""
    calls = []
    monkeypatch.setattr("app.engines.analyst_calibration.run_calibration_update",
                        lambda region="us": calls.append(region) or {"ok": True})

    from app.workers.scheduler import job_lead_analyst_calibration
    job_lead_analyst_calibration()
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# job_analyst_research_cleanup (retention-based deletion, added 2026-04-17)
# ---------------------------------------------------------------------------


def _ensure_analyst_research_table(conn):
    """analyst_research is created by the analyst engine at runtime, not by
    migrations. Seed the minimal schema the cleanup job needs."""
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_research (
            symbol TEXT,
            region TEXT,
            run_ts TEXT,
            view TEXT
        )
    """))


def _seed_analyst_research(conn, symbol, days_ago):
    """Insert a minimal analyst_research row with run_ts offset by -days_ago days."""
    from datetime import datetime, timedelta, timezone
    _ensure_analyst_research_table(conn)
    run_ts = datetime.now(timezone.utc) - timedelta(days=days_ago)
    conn.execute(
        text(
            "INSERT INTO analyst_research (symbol, region, run_ts, view) "
            "VALUES (:sym, 'us', :rts, 'NEUTRAL')"
        ),
        {"sym": symbol, "rts": run_ts.isoformat()},
    )


def test_analyst_research_cleanup_deletes_old_rows(db_engine, monkeypatch):
    """Rows older than retention are deleted; fresh rows survive."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setenv("ANALYST_RESEARCH_RETENTION_DAYS", "30")
    with db_engine.begin() as conn:
        _seed_analyst_research(conn, "OLD", days_ago=35)
        _seed_analyst_research(conn, "FRESH", days_ago=10)

    from app.workers.scheduler import job_analyst_research_cleanup
    result = job_analyst_research_cleanup()

    assert result["ok"] is True
    assert result["deleted"] == 1

    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT symbol FROM analyst_research")).fetchall()
    surviving = {r[0] for r in rows}
    assert surviving == {"FRESH"}


def test_analyst_research_cleanup_respects_retention_env(db_engine, monkeypatch):
    """Bumping retention to 90 days preserves rows the 30-day policy would delete."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setenv("ANALYST_RESEARCH_RETENTION_DAYS", "90")
    with db_engine.begin() as conn:
        _seed_analyst_research(conn, "DAY_35", days_ago=35)
        _seed_analyst_research(conn, "DAY_100", days_ago=100)

    from app.workers.scheduler import job_analyst_research_cleanup
    result = job_analyst_research_cleanup()

    assert result["ok"] is True
    assert result["deleted"] == 1  # Only DAY_100 deleted

    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT symbol FROM analyst_research")).fetchall()
    assert {r[0] for r in rows} == {"DAY_35"}


def test_analyst_research_cleanup_noop_when_retention_zero(db_engine, monkeypatch):
    """Retention=0 is the safety valve — nothing deleted regardless of age."""
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    monkeypatch.setenv("ANALYST_RESEARCH_RETENTION_DAYS", "0")
    with db_engine.begin() as conn:
        _seed_analyst_research(conn, "ANCIENT", days_ago=365)

    from app.workers.scheduler import job_analyst_research_cleanup
    result = job_analyst_research_cleanup()

    assert result.get("skipped") is True
    assert result["retention_days"] == 0

    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM analyst_research")).scalar()
    assert count == 1, "No rows should be deleted when retention is disabled"
