"""Tests for investment goals engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.investment_goals import (
    upsert_goal,
    fetch_goals,
    delete_goal,
    compute_goal_progress,
    goal_adjusted_bond_pct,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── CRUD tests ──────────────────────────────────────────────────────────────


def test_upsert_and_fetch(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    # Create two goals
    r1 = upsert_goal("user1", {
        "name": "Retirement",
        "goal_type": "retirement",
        "target_amount": 1_000_000,
        "timeline_years": 20,
        "monthly_contribution": 2000,
    })
    assert r1["ok"] is True
    assert r1["goal"]["name"] == "Retirement"

    r2 = upsert_goal("user1", {
        "name": "House",
        "goal_type": "house",
        "target_amount": 100_000,
        "timeline_years": 5,
        "monthly_contribution": 1500,
    })
    assert r2["ok"] is True

    goals = fetch_goals("user1")
    assert len(goals) == 2
    names = {g["name"] for g in goals}
    assert "Retirement" in names
    assert "House" in names


def test_update_goal(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    r = upsert_goal("user1", {
        "name": "Education",
        "goal_type": "education",
        "target_amount": 50_000,
        "timeline_years": 10,
    })
    goal_id = r["goal"]["id"]

    # Update
    r2 = upsert_goal("user1", {"target_amount": 75_000}, goal_id=goal_id)
    assert r2["ok"] is True
    assert r2["goal"]["target_amount"] == 75_000


def test_delete_soft(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    r = upsert_goal("user1", {
        "name": "Travel",
        "goal_type": "custom",
        "target_amount": 10_000,
        "timeline_years": 2,
    })
    goal_id = r["goal"]["id"]

    delete_goal("user1", goal_id)

    goals = fetch_goals("user1")
    assert len(goals) == 0

    # But it's still in DB
    with db_engine.connect() as conn:
        row = conn.execute(text("SELECT archived FROM user_goals WHERE id = :gid"), {"gid": goal_id}).fetchone()
    assert row[0] == 1


# ── Progress tests ──────────────────────────────────────────────────────────


def test_progress_on_track(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "Retirement",
        "goal_type": "retirement",
        "target_amount": 100_000,
        "timeline_years": 10,
        "monthly_contribution": 1000,  # 1000 * 120 = 120,000 > 100,000
        "current_value": 20_000,
    })

    progress = compute_goal_progress("user1")
    assert len(progress) == 1
    p = progress[0]
    assert p["on_track"] is True
    assert p["pct_progress"] == 20.0
    assert p["shortfall_pct"] == 0  # projected exceeds target


def test_progress_behind(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "House",
        "goal_type": "house",
        "target_amount": 200_000,
        "timeline_years": 3,
        "monthly_contribution": 500,  # 500 * 36 = 18,000 + 10,000 = 28,000 << 200,000
        "current_value": 10_000,
    })

    progress = compute_goal_progress("user1")
    assert len(progress) == 1
    p = progress[0]
    assert p["on_track"] is False
    assert p["pct_progress"] == 5.0
    assert p["shortfall_pct"] > 0
    assert p["monthly_needed"] > 500  # Need more than current contribution


# ── Bond allocation tests ──────────────────────────────────────────────────


def test_bond_pct_short_timeline(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "Emergency",
        "goal_type": "emergency",
        "target_amount": 30_000,
        "timeline_years": 2,  # < 3 years → 40% bonds
    })

    result = goal_adjusted_bond_pct("user1")
    assert result["bond_pct"] == 0.40
    assert result["timeline_years"] == 2


def test_bond_pct_medium_timeline(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "House",
        "goal_type": "house",
        "target_amount": 100_000,
        "timeline_years": 5,  # 3-7 years → 25% bonds
    })

    result = goal_adjusted_bond_pct("user1")
    assert result["bond_pct"] == 0.25


def test_bond_pct_long_timeline(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "Retirement",
        "goal_type": "retirement",
        "target_amount": 1_000_000,
        "timeline_years": 25,  # >15 years → 5% bonds
    })

    result = goal_adjusted_bond_pct("user1")
    assert result["bond_pct"] == 0.05


def test_bond_pct_no_goals(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    result = goal_adjusted_bond_pct("user_no_goals")
    assert result["bond_pct"] == 0


def test_bond_pct_shortest_wins(db_engine, monkeypatch):
    """When multiple goals, shortest timeline drives bond allocation."""
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)

    upsert_goal("user1", {
        "name": "Retirement",
        "goal_type": "retirement",
        "target_amount": 1_000_000,
        "timeline_years": 25,
    })
    upsert_goal("user1", {
        "name": "House",
        "goal_type": "house",
        "target_amount": 100_000,
        "timeline_years": 2,  # This one drives → 40%
    })

    result = goal_adjusted_bond_pct("user1")
    assert result["bond_pct"] == 0.40
    assert result["timeline_years"] == 2


def test_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.investment_goals.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.investment_goals.INVESTMENT_GOALS_ENABLED", False)

    r = upsert_goal("user1", {"name": "X", "target_amount": 100, "timeline_years": 5})
    assert r.get("skipped") is True

    goals = fetch_goals("user1")
    assert goals == []

    result = goal_adjusted_bond_pct("user1")
    assert result["bond_pct"] == 0
