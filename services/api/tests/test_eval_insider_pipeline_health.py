"""Phase 7.18d — tests for `eval_insider_pipeline_health`.

Verifies the cron-alive sub-check distinguishes "dead pipeline" (no run
within 14d) from "alive but slow" (recent data_freshness write OR recent
engine_run_state row).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text


pytestmark = pytest.mark.integration


@pytest.fixture
def patched_engine(db_engine, monkeypatch):
    """Same pattern as test_eval_data_freshness_covered_universe — patch the
    `from ..db import get_engine` snapshot in integration_eval."""
    from app.evals import integration_eval as ie_mod
    monkeypatch.setattr(ie_mod, "get_engine", lambda: db_engine)
    return db_engine


def _seed_freshness(conn, last_refreshed: datetime | None) -> None:
    lr = last_refreshed.isoformat() if last_refreshed else None
    conn.execute(text("""
        INSERT INTO data_freshness
          (symbol, source, region, last_refreshed, consecutive_failures)
        VALUES ('AAPL', 'insider_signals', 'us', :lr, 0)
    """), {"lr": lr})


def _seed_engine_run(conn, job_name: str, created_at: datetime) -> None:
    conn.execute(text("""
        INSERT INTO engine_run_state
          (run_id, job_name, status, attempt_count, max_attempts, created_at, updated_at)
        VALUES (:rid, :jn, 'success', 1, 1, :ts, :ts)
    """), {"rid": f"r-{job_name}-{created_at.isoformat()}",
            "jn": job_name, "ts": created_at.isoformat()})


def test_insider_alive_via_recent_data_freshness(patched_engine):
    """data_freshness MAX(last_refreshed) within 14d → alive."""
    now = datetime.now(timezone.utc)
    with patched_engine.begin() as c:
        _seed_freshness(c, now - timedelta(days=1))

    from app.evals.integration_eval import eval_insider_pipeline_health
    out = eval_insider_pipeline_health()
    assert out["ok"] is True
    assert out["passed"] is True
    assert out["metrics"]["latest_refreshed"] is not None


def test_insider_dead_when_both_sources_stale(patched_engine):
    """data_freshness > 14d AND no engine_run_state row → dead."""
    now = datetime.now(timezone.utc)
    with patched_engine.begin() as c:
        _seed_freshness(c, now - timedelta(days=20))

    from app.evals.integration_eval import eval_insider_pipeline_health
    out = eval_insider_pipeline_health()
    assert out["ok"] is True
    assert out["passed"] is False
    assert any("pipeline dead" in f for f in out["failures"])


def test_insider_alive_via_engine_run_state(patched_engine):
    """data_freshness stale (20d) BUT engine_run_state has recent run → alive."""
    now = datetime.now(timezone.utc)
    with patched_engine.begin() as c:
        _seed_freshness(c, now - timedelta(days=20))
        _seed_engine_run(c, "insider_signals.refresh", now - timedelta(hours=2))

    from app.evals.integration_eval import eval_insider_pipeline_health
    out = eval_insider_pipeline_health()
    assert out["ok"] is True
    assert out["passed"] is True


def test_insider_no_data_gives_benefit_of_doubt(patched_engine):
    """No data_freshness rows AND no engine_run_state rows → skipped, passes."""
    # Empty DB (no seeding)
    from app.evals.integration_eval import eval_insider_pipeline_health
    out = eval_insider_pipeline_health()
    assert out["ok"] is True
    assert out["passed"] is True  # benefit of doubt
    assert out.get("skipped") is True
    assert out["metrics"]["reason"] == "no_insider_data"
