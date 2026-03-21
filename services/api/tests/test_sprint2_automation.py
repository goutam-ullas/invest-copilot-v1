"""Tests for Sprint 2 automation features: reconcile_broker_sync, pending action reminders, asset class imbalance."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.action_loop import (
    create_action_items_from_review,
    reconcile_broker_sync,
    list_actions,
    expire_stale_actions,
)
from app.engines.advisor_insights import _pending_action_reminders


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# reconcile_broker_sync
# ---------------------------------------------------------------------------

def test_reconcile_no_changes(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    old = [{"symbol": "AAPL", "qty": 100}]
    new = [{"symbol": "AAPL", "qty": 100}]
    result = reconcile_broker_sync("user1", old, new)
    assert result["ok"] is True
    assert result["auto_completed"] == 0


def test_reconcile_sell_detected(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # Create a pending trim action for AAPL
    review = {
        "actions": [
            {"action_category": "sell", "action_type": "trim", "symbol": "AAPL", "description": "Trim AAPL", "tradeoff": "test"},
        ],
        "attention_items": [
            {"severity": "high", "type": "concentration", "title": "AAPL heavy"},
        ],
    }
    create_action_items_from_review("user1", review)
    # Verify pending
    items = list_actions("user1", status="pending")
    assert len(items["items"]) == 1

    # Simulate broker sync showing qty decreased
    old = [{"symbol": "AAPL", "qty": 100}]
    new = [{"symbol": "AAPL", "qty": 80}]
    result = reconcile_broker_sync("user1", old, new)
    assert result["ok"] is True
    assert result["auto_completed"] == 1
    assert result["details"][0]["symbol"] == "AAPL"
    assert result["details"][0]["direction"] == "sell"

    # Action should now be auto_detected
    items = list_actions("user1", status="pending")
    assert len(items["items"]) == 0


def test_reconcile_buy_detected(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # Create a pending buy action
    review = {
        "actions": [
            {"action_category": "contribution", "action_type": "add_position", "symbol": "VTI", "description": "Buy VTI", "tradeoff": "test"},
        ],
        "attention_items": [],
    }
    create_action_items_from_review("user1", review)

    old = [{"symbol": "VTI", "qty": 0}]
    new = [{"symbol": "VTI", "qty": 50}]
    result = reconcile_broker_sync("user1", old, new)
    assert result["ok"] is True
    assert result["auto_completed"] == 1


def test_reconcile_no_matching_action(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # No pending actions exist
    old = [{"symbol": "GOOG", "qty": 100}]
    new = [{"symbol": "GOOG", "qty": 50}]
    result = reconcile_broker_sync("user1", old, new)
    assert result["ok"] is True
    assert result["auto_completed"] == 0


def test_reconcile_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.action_loop.ACTION_LOOP_ENABLED", False)
    result = reconcile_broker_sync("user1", [], [])
    assert result.get("skipped") is True


# ---------------------------------------------------------------------------
# pending action reminders
# ---------------------------------------------------------------------------

def test_no_pending_actions_no_reminder(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    reminders = _pending_action_reminders(db_engine, "user1")
    assert len(reminders) == 0


def test_recent_actions_no_reminder(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # Create a pending action (just created, not 3 days old)
    review = {
        "actions": [
            {"action": "trim", "symbol": "AAPL", "description": "Trim AAPL", "tradeoff": "test"},
        ],
        "attention_items": [],
    }
    create_action_items_from_review("user1", review)
    reminders = _pending_action_reminders(db_engine, "user1")
    # Should be 0 because action is fresh, not 3 days old
    assert len(reminders) == 0


def test_old_actions_trigger_reminder(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # Create a pending action and backdate it
    review = {
        "actions": [
            {"action": "trim", "symbol": "AAPL", "description": "Trim AAPL", "tradeoff": "test"},
        ],
        "attention_items": [],
    }
    create_action_items_from_review("user1", review)
    # Backdate the action to 5 days ago
    with db_engine.connect() as conn:
        conn.execute(text("""
            UPDATE action_items
            SET created_at = datetime('now', '-5 days')
            WHERE user_id = 'user1'
        """))
        conn.commit()

    reminders = _pending_action_reminders(db_engine, "user1")
    assert len(reminders) == 1
    assert reminders[0]["type"] == "action_reminder"
    assert "1 pending action" in reminders[0]["headline"]


# ---------------------------------------------------------------------------
# expire_stale_actions
# ---------------------------------------------------------------------------

def test_expire_stale(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    review = {
        "actions": [
            {"action": "trim", "symbol": "AAPL", "description": "Trim AAPL", "tradeoff": "test"},
        ],
        "attention_items": [],
    }
    create_action_items_from_review("user1", review)
    # Backdate to 31 days ago
    with db_engine.connect() as conn:
        conn.execute(text("""
            UPDATE action_items
            SET created_at = datetime('now', '-31 days')
            WHERE user_id = 'user1'
        """))
        conn.commit()

    result = expire_stale_actions(days=30)
    assert result["ok"] is True
    assert result["expired"] >= 1

    # Should now be expired
    items = list_actions("user1", status="pending")
    assert len(items["items"]) == 0
