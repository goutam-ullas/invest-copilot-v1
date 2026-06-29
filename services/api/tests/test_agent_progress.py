from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import agent_progress


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.agent_progress.get_engine", lambda: eng)
    return eng


def test_stage_index_for_tool_known_and_alias():
    # primary tool
    assert agent_progress.stage_index_for_tool("portfolio_review", "portfolio_summary") == 0
    # alias maps to the same stage as its primary
    assert agent_progress.stage_index_for_tool("portfolio_review", "factor_attribution") == 0
    assert agent_progress.stage_index_for_tool("portfolio_review", "finalize_portfolio_review") == 5
    # unknown tool / unknown agent → None (caller no-ops)
    assert agent_progress.stage_index_for_tool("portfolio_review", "nope") is None
    assert agent_progress.stage_index_for_tool("bogus_agent", "portfolio_summary") is None


def test_total_and_reference():
    assert agent_progress.total_stages("top_down") == 6
    assert agent_progress.total_stages("deploy_verify") == 4
    ref = agent_progress.stages_reference("portfolio_review")
    assert [s["index"] for s in ref] == [0, 1, 2, 3, 4, 5]


def test_no_run_id_is_safe_noop(db_engine):
    assert agent_progress.start_run(None, "portfolio_review")["skipped"] is True
    assert agent_progress.emit_stage(None, 0, "x")["skipped"] is True
    assert agent_progress.mark_complete(None)["skipped"] is True


def test_full_lifecycle(db_engine):
    rid = "run-abc"
    assert agent_progress.start_run(rid, "portfolio_review", scope_key="user-1", user_id="user-1")["ok"]

    snap = agent_progress.get_progress(rid)
    assert snap["agent_type"] == "portfolio_review"
    assert snap["status"] == "queued"
    assert snap["total_stages"] == 6

    # advance through a couple of stages
    agent_progress.emit_stage(rid, 1, "portfolio_stress_ranking", detail="ranking")
    snap = agent_progress.get_progress(rid)
    assert snap["status"] == "running"
    assert snap["current_stage_index"] == 1
    assert 0 in snap["completed_stage_indices"]  # earlier stage marked done
    assert snap["detail"] == "ranking"

    agent_progress.emit_stage(rid, 3, "portfolio_adversarial_challenge")
    # out-of-order emit must not regress the bar
    agent_progress.emit_stage(rid, 2, "portfolio_thesis_coherence")
    snap = agent_progress.get_progress(rid)
    assert snap["current_stage_index"] == 3

    agent_progress.mark_complete(rid)
    snap = agent_progress.get_progress(rid)
    assert snap["status"] == "complete"
    assert snap["completed_stage_indices"] == [0, 1, 2, 3, 4, 5]
    assert snap["finished_at"] is not None


def test_emit_without_start_creates_row(db_engine):
    rid = "run-def"
    agent_progress.emit_stage(rid, 0, "market_pulse")
    snap = agent_progress.get_progress(rid)
    assert snap is not None
    assert snap["status"] == "running"
    assert snap["current_stage_index"] == 0


def test_mark_failed(db_engine):
    rid = "run-ghi"
    agent_progress.start_run(rid, "deploy_verify", scope_key="batch-9")
    agent_progress.mark_failed(rid, "boom")
    snap = agent_progress.get_progress(rid)
    assert snap["status"] == "failed"
    assert snap["error_reason"] == "boom"
