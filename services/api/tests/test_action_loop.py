"""Tests for the action loop engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.action_loop import (
    create_action_items_from_review,
    list_actions,
    complete_action,
    skip_action,
    expire_stale_actions,
    ACTION_LOOP_ENABLED,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _mock_review_result(symbols=None):
    """Build a fake portfolio review result with actions."""
    symbols = symbols or ["AAPL", "MSFT"]
    actions = []
    for sym in symbols:
        actions.append({
            "action_category": "trim",
            "symbol": sym,
            "severity": "high",
            "urgency": "act_now",
            "description": f"Trim {sym} by 2% to reduce concentration",
            "action": f"Reduce {sym} position",
            "current_weight_pct": 15.0,
            "target_weight_pct": 13.0,
            "explanation": f"{sym} is overweight",
        })
    return {"ok": True, "actions": actions, "attention_items": []}


# ── Create action items ───────────────────────────────────────────────────────


def test_create_from_review(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    result = create_action_items_from_review("user1", _mock_review_result())
    assert result["ok"] is True
    assert result["created"] == 2
    assert result["skipped_duplicates"] == 0


def test_create_deduplicates(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # First call creates
    r1 = create_action_items_from_review("user1", _mock_review_result())
    assert r1["created"] == 2
    # Second call with same data skips
    r2 = create_action_items_from_review("user1", _mock_review_result())
    assert r2["created"] == 0
    assert r2["skipped_duplicates"] == 2


def test_create_empty_actions(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    result = create_action_items_from_review("user1", {"ok": True, "actions": []})
    assert result["ok"] is True
    assert result["created"] == 0


def test_create_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.action_loop.ACTION_LOOP_ENABLED", False)
    result = create_action_items_from_review("user1", _mock_review_result())
    assert result.get("skipped") is True


# ── List actions ──────────────────────────────────────────────────────────────


def test_list_actions_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    result = list_actions("user1")
    assert result["ok"] is True
    assert result["items"] == []


def test_list_actions_after_create(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result())
    result = list_actions("user1")
    assert result["ok"] is True
    assert len(result["items"]) == 2
    # All should be pending
    for item in result["items"]:
        assert item["status"] == "pending"
        assert item["action_type"] == "trim"
        assert item["urgency"] == "act_now"


def test_list_actions_status_filter(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result())
    # No completed items yet
    result = list_actions("user1", status="completed")
    assert result["ok"] is True
    assert len(result["items"]) == 0
    # But pending exist
    result = list_actions("user1", status="pending")
    assert len(result["items"]) == 2


def test_list_actions_user_isolation(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result())
    create_action_items_from_review("user2", _mock_review_result(["GOOG"]))
    r1 = list_actions("user1")
    r2 = list_actions("user2")
    assert len(r1["items"]) == 2
    assert len(r2["items"]) == 1


# ── Complete action ───────────────────────────────────────────────────────────


def test_complete_action(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    # Ensure portfolio_lots table has the right columns
    create_action_items_from_review("user1", _mock_review_result(["AAPL"]))
    items = list_actions("user1")["items"]
    action_id = items[0]["action_id"]

    result = complete_action("user1", action_id, lot_data={
        "symbol": "AAPL",
        "action": "sell",
        "qty": 10,
        "price": 195.0,
        "trade_date": "2026-03-21",
    })
    assert result["ok"] is True
    assert result["lot_id"] is not None

    # Verify status changed
    items = list_actions("user1")["items"]
    assert items[0]["status"] == "completed"
    assert items[0]["completed_at"] is not None


def test_complete_action_without_lot(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result(["AAPL"]))
    items = list_actions("user1")["items"]
    action_id = items[0]["action_id"]

    result = complete_action("user1", action_id)
    assert result["ok"] is True
    assert result["lot_id"] is None

    items = list_actions("user1")["items"]
    assert items[0]["status"] == "completed"


def test_complete_action_not_found(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    result = complete_action("user1", "nonexistent")
    assert result["ok"] is False
    assert result["error"] == "action_not_found"


def test_complete_already_completed(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result(["AAPL"]))
    items = list_actions("user1")["items"]
    action_id = items[0]["action_id"]

    complete_action("user1", action_id)
    result = complete_action("user1", action_id)
    assert result["ok"] is False
    assert "already" in result["error"]


# ── Skip action ───────────────────────────────────────────────────────────────


def test_skip_action(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result(["AAPL"]))
    items = list_actions("user1")["items"]
    action_id = items[0]["action_id"]

    result = skip_action("user1", action_id, reason="Don't agree")
    assert result["ok"] is True

    items = list_actions("user1")["items"]
    skipped = [i for i in items if i["action_id"] == action_id][0]
    assert skipped["status"] == "skipped"
    assert skipped["skip_reason"] == "Don't agree"


def test_skip_action_not_found(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    result = skip_action("user1", "nonexistent")
    assert result["ok"] is False


# ── Action data parsing ───────────────────────────────────────────────────────


def test_action_data_json_parsed(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.action_loop.get_engine", lambda: db_engine)
    create_action_items_from_review("user1", _mock_review_result(["AAPL"]))
    items = list_actions("user1")["items"]
    assert items[0]["action_data"]["current_weight_pct"] == 15.0
    assert items[0]["action_data"]["target_weight_pct"] == 13.0
    assert items[0]["action_data"]["explanation"] == "AAPL is overweight"
