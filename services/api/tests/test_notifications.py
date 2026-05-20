"""Tests for app.engines.notifications.

Covers enqueue/list/mark_opened/mark_dismissed/unread_count round-trips
and the convenience helpers used by the Lead Analyst completion hook.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import notifications as nt


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "notifications_test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.notifications.get_engine", lambda: eng)
    # list_active_runs joins-as-reads from analyst_run_progress, which
    # has its own get_engine import — patch it too so test isolation
    # holds across both modules.
    monkeypatch.setattr("app.engines.analyst_progress.get_engine", lambda: eng)
    return eng


def test_enqueue_creates_in_app_delivered_row(db_engine):
    r = nt.enqueue("user-1", "analyst_run_complete", {"symbol": "AAPL"})
    assert r["ok"]
    items = nt.list_for_user("user-1")
    assert len(items) == 1
    item = items[0]
    assert item["kind"] == "analyst_run_complete"
    assert item["payload"]["symbol"] == "AAPL"
    assert item["delivered_in_app_at"] is not None
    assert item["opened_at"] is None
    assert item["dismissed_at"] is None


def test_unread_count(db_engine):
    nt.enqueue("u", "k1", {"i": 1})
    nt.enqueue("u", "k2", {"i": 2})
    nt.enqueue("u", "k3", {"i": 3})
    assert nt.unread_count("u") == 3
    items = nt.list_for_user("u", only_unread=True)
    nt.mark_opened(items[0]["id"], "u")
    assert nt.unread_count("u") == 2


def test_mark_opened_is_user_scoped(db_engine):
    nt.enqueue("u1", "k", {})
    items = nt.list_for_user("u1")
    nid = items[0]["id"]
    # Wrong user can't open it
    r = nt.mark_opened(nid, "u2")
    assert r["ok"] and not r["updated"]
    # Correct user can
    r = nt.mark_opened(nid, "u1")
    assert r["ok"] and r["updated"]
    # Re-marking is a no-op
    r = nt.mark_opened(nid, "u1")
    assert r["ok"] and not r["updated"]


def test_dismissed_rows_excluded_from_list(db_engine):
    nt.enqueue("u", "k", {})
    items = nt.list_for_user("u")
    nid = items[0]["id"]
    nt.mark_dismissed(nid, "u")
    assert nt.list_for_user("u") == []


def test_only_unread_filter(db_engine):
    nt.enqueue("u", "a", {"i": 1})
    nt.enqueue("u", "b", {"i": 2})
    items = nt.list_for_user("u")
    nt.mark_opened(items[0]["id"], "u")
    unread = nt.list_for_user("u", only_unread=True)
    assert len(unread) == 1
    # The remaining unread one should be the OTHER kind
    assert unread[0]["kind"] != items[0]["kind"]


def test_no_user_id_is_safe_no_op(db_engine):
    r = nt.enqueue(None, "k", {})
    assert r["ok"] and r["skipped"]


def test_thread_local_user_context():
    assert nt.get_current_user_id() is None
    nt.set_current_user_id("abc")
    assert nt.get_current_user_id() == "abc"
    nt.set_current_user_id(None)
    assert nt.get_current_user_id() is None


def test_notify_analyst_run_complete_helper(db_engine):
    nt.notify_analyst_run_complete(
        user_id="u",
        symbol="aapl",
        run_id="rid-1",
        view="POSITIVE",
        conviction_score=72,
    )
    items = nt.list_for_user("u")
    assert len(items) == 1
    assert items[0]["kind"] == "analyst_run_complete"
    assert items[0]["payload"]["symbol"] == "AAPL"
    assert items[0]["payload"]["run_id"] == "rid-1"
    assert items[0]["payload"]["view"] == "POSITIVE"
    assert items[0]["payload"]["conviction_score"] == 72


def test_notify_analyst_run_failed_helper(db_engine):
    nt.notify_analyst_run_failed(
        user_id="u",
        symbol="MSFT",
        run_id="rid-2",
        reason="LLM timeout after 600s",
    )
    items = nt.list_for_user("u")
    assert items[0]["kind"] == "analyst_run_failed"
    assert "timeout" in items[0]["payload"]["reason"]


def test_list_active_runs_reads_from_analyst_run_progress(db_engine):
    """list_active_runs is a JOIN-like read across the Phase B
    analyst_run_progress table — verify it returns rows there."""
    from app.engines import analyst_progress as ap
    ap.start_run("rid-active-1", "AAPL", "u")
    ap.emit_stage("rid-active-1", 1, "propose_scenarios")
    ap.start_run("rid-active-2", "MSFT", "u")
    # Different user — should not appear in u's active list
    ap.start_run("rid-other", "GOOGL", "other-user")
    # Already-complete run — should not appear in active list
    ap.start_run("rid-done", "NVDA", "u")
    ap.mark_complete("rid-done")

    active = nt.list_active_runs("u")
    syms = sorted([r["symbol"] for r in active])
    assert syms == ["AAPL", "MSFT"]
    # AAPL is at stage 1
    aapl = next(r for r in active if r["symbol"] == "AAPL")
    assert aapl["current_stage_index"] == 1
    assert aapl["status"] == "running"
