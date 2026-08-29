"""Tests for app.engines.analyst_progress.

Covers the read/write round-trip on the analyst_run_progress table:
- start_run creates 'queued' rows
- emit_stage advances current_stage_index and tracks completed indices
- emit_stage out-of-order doesn't regress the visible stage
- mark_complete flips terminal state with all stages marked done
- mark_failed persists the error_reason
- get_progress returns None for unknown run_ids
- Thread-local set/get round-trips
- Tool-to-stage mapping is correct for the 7-stage LA sequence
- None run_id paths safely no-op
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import analyst_progress as ap


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "progress_test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: eng)
    return eng


def test_start_run_creates_queued_row(db_engine):
    r = ap.start_run("run-1", "AAPL", "user-xyz")
    assert r["ok"] is True
    p = ap.get_progress("run-1")
    assert p is not None
    assert p["status"] == "queued"
    assert p["symbol"] == "AAPL"
    assert p["user_id"] == "user-xyz"
    assert p["current_stage_index"] is None


def test_emit_stage_advances_index_and_completed(db_engine):
    ap.start_run("run-2", "MSFT", "user-a")
    ap.emit_stage("run-2", 0, "understand_symbol")
    p = ap.get_progress("run-2")
    assert p["status"] == "running"
    assert p["current_stage_index"] == 0
    assert p["completed_stage_indices"] == []

    ap.emit_stage("run-2", 2, "run_scenario_valuation")
    p = ap.get_progress("run-2")
    assert p["current_stage_index"] == 2
    assert sorted(p["completed_stage_indices"]) == [0, 1]


def test_out_of_order_emit_does_not_regress(db_engine):
    ap.start_run("run-3", "TSLA", "u")
    ap.emit_stage("run-3", 3, "run_scenario_stress")
    ap.emit_stage("run-3", 1, "propose_scenarios")
    p = ap.get_progress("run-3")
    assert p["current_stage_index"] == 3  # didn't regress to 1
    # The out-of-order index gets added to completed
    assert 1 in p["completed_stage_indices"]


def test_mark_complete_marks_all_stages_done(db_engine):
    ap.start_run("run-4", "NVDA", "u")
    ap.emit_stage("run-4", 0, "understand_symbol")
    ap.mark_complete("run-4")
    p = ap.get_progress("run-4")
    assert p["status"] == "complete"
    assert p["current_stage_index"] == len(ap.STAGES) - 1
    assert sorted(p["completed_stage_indices"]) == list(range(len(ap.STAGES)))
    assert p["finished_at"] is not None


def test_mark_failed_persists_reason(db_engine):
    ap.start_run("run-5", "GOOGL", "u")
    ap.emit_stage("run-5", 1, "propose_scenarios")
    ap.mark_failed("run-5", "LLM timeout")
    p = ap.get_progress("run-5")
    assert p["status"] == "failed"
    assert p["error_reason"] == "LLM timeout"
    assert p["finished_at"] is not None


def test_get_progress_returns_none_for_unknown_run(db_engine):
    assert ap.get_progress("nonexistent-run-id") is None


def test_thread_local_set_get_clear():
    assert ap.get_current_run_id() is None
    ap.set_current_run_id("xyz-123")
    assert ap.get_current_run_id() == "xyz-123"
    ap.set_current_run_id(None)
    assert ap.get_current_run_id() is None


def test_tool_to_stage_mapping():
    assert ap.stage_index_for_tool("understand_symbol") == 0
    assert ap.stage_index_for_tool("propose_scenarios") == 1
    assert ap.stage_index_for_tool("run_scenario_valuation") == 2
    assert ap.stage_index_for_tool("run_scenario_stress") == 3
    assert ap.stage_index_for_tool("submit_valuation_scorecard") == 4
    assert ap.stage_index_for_tool("adversarial_challenge") == 4
    assert ap.stage_index_for_tool("bull_champion") == 4
    # Was ABSENT from the map, so an agent doing this work advanced no visible
    # stage — despite it being the one of the three outputs that is genuinely
    # enforced.
    assert ap.stage_index_for_tool("submit_narrative_sensitivity") == 4
    assert ap.stage_index_for_tool("finalize_report") == 5
    # Removed with the blend it served.
    assert ap.stage_index_for_tool("reconcile_scenario_methods") is None
    assert ap.stage_index_for_tool("") is None
    assert ap.stage_index_for_tool("unknown_helper_tool") is None


def test_none_run_id_paths_are_no_op(db_engine):
    assert ap.start_run(None, "AAPL")["skipped"]
    assert ap.emit_stage(None, 0, "x")["skipped"]
    assert ap.mark_complete(None)["skipped"]
    assert ap.mark_failed(None, "reason")["skipped"]


def test_emit_stage_without_prior_start_run_still_creates_row(db_engine):
    # Defensive: if the queue worker fires before start_run was called,
    # the first emit_stage should still create the row rather than drop
    # the progress signal.
    ap.emit_stage("orphan-run", 2, "run_scenario_valuation")
    p = ap.get_progress("orphan-run")
    assert p is not None
    assert p["status"] == "running"
    assert p["current_stage_index"] == 2


def test_stages_reference_returns_six_user_facing_stages():
    """Six since 2026-08-29 — `reconcile_scenario_methods` was removed with the
    blend it existed to serve. The count is asserted rather than derived so a
    silent renumbering of a user-visible progress bar cannot pass."""
    stages = ap.stages_reference()
    assert len(stages) == 6
    assert all("label" in s and "name" in s and "index" in s for s in stages)
    labels = [s["label"] for s in stages]
    assert "Reading the business" in labels
    assert "Writing the thesis" in labels


def test_idempotent_start_run(db_engine):
    """Calling start_run twice with the same run_id shouldn't blow up
    (queue retries can re-fire the seed) — it should keep the row."""
    r1 = ap.start_run("idem-run", "AAPL", "user-1")
    r2 = ap.start_run("idem-run", "AAPL", "user-1")
    assert r1["ok"] and r2["ok"]
    p = ap.get_progress("idem-run")
    assert p is not None
    assert p["symbol"] == "AAPL"
