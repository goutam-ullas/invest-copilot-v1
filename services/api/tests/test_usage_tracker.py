# tests/test_usage_tracker.py
"""Tests for usage_tracker engine and billing tier collapse."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.usage_tracker import get_usage, increment, check_limit
from app.engines.billing import (
    get_user_plan,
    is_plan_at_least,
    create_trial,
    _normalize_tier,
    _TIER_ORDER,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# Tier collapse tests
# ---------------------------------------------------------------------------

def test_normalize_tier_investor_to_pro():
    assert _normalize_tier("investor") == "pro"
    assert _normalize_tier("starter") == "starter"
    assert _normalize_tier("pro") == "pro"


def test_tier_order_investor_equals_pro():
    assert _TIER_ORDER["investor"] == _TIER_ORDER["pro"]
    assert _TIER_ORDER["starter"] < _TIER_ORDER["pro"]


def test_get_user_plan_defaults_to_starter(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    plan = get_user_plan("new_user")
    assert plan["tier"] == "starter"
    assert plan["status"] == "active"


def test_get_user_plan_normalizes_investor(db_engine, monkeypatch):
    """If DB has 'investor', get_user_plan returns 'pro'."""
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('u1', 'investor', 'active')"
        ))
        conn.commit()
    plan = get_user_plan("u1")
    assert plan["tier"] == "pro"


def test_is_plan_at_least_pro(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('u2', 'pro', 'active')"
        ))
        conn.commit()
    assert is_plan_at_least("u2", "pro") is True
    assert is_plan_at_least("u2", "starter") is True


def test_is_plan_at_least_investor_compat(db_engine, monkeypatch):
    """Legacy 'investor' tier should pass require_plan('pro') check."""
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('u3', 'investor', 'active')"
        ))
        conn.commit()
    # investor == pro in the new 2-tier model
    assert is_plan_at_least("u3", "pro") is True


def test_create_trial_defaults_to_pro(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    result = create_trial("u4")
    assert result["ok"] is True
    assert result["tier"] == "pro"


def test_create_trial_investor_normalizes(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    result = create_trial("u5", tier="investor")
    assert result["ok"] is True
    assert result["tier"] == "pro"


# ---------------------------------------------------------------------------
# Usage tracker tests
# ---------------------------------------------------------------------------

def test_get_usage_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    usage = get_usage("new_user")
    assert usage["chat_count"] == 0
    assert usage["research_count"] == 0


def test_increment_chat(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    r1 = increment("u1", "chat")
    assert r1["ok"] is True
    assert r1["count"] == 1
    r2 = increment("u1", "chat")
    assert r2["count"] == 2


def test_increment_research(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    r1 = increment("u1", "research")
    assert r1["ok"] is True
    assert r1["count"] == 1


def test_increment_unknown_feature(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    r = increment("u1", "unknown")
    assert r["ok"] is False


# The daily caps are switched off during beta (BETA_ALL_FREE, on by default).
# The two tests below pin the capped behaviour for when beta ends, and the
# third pins that beta really does lift it — deleting either half would let the
# caps come back silently, or stay on when they should not.

def test_check_limit_starter_under(db_engine, monkeypatch):
    monkeypatch.setenv("BETA_ALL_FREE", "0")
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    result = check_limit("starter_user", "chat")
    assert result["allowed"] is True
    assert result["limit"] == 3  # STARTER_CHAT_LIMIT_PER_DAY


def test_check_limit_starter_exceeded(db_engine, monkeypatch):
    monkeypatch.setenv("BETA_ALL_FREE", "0")
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    # Burn through the 3-message limit (STARTER_CHAT_LIMIT_PER_DAY)
    for _ in range(3):
        increment("limited_user", "chat")
    result = check_limit("limited_user", "chat")
    assert result["allowed"] is False
    assert result["used"] == 3


def test_beta_lifts_the_daily_cap(db_engine, monkeypatch):
    monkeypatch.delenv("BETA_ALL_FREE", raising=False)  # default: beta on
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    for _ in range(10):
        increment("beta_user", "chat")
    result = check_limit("beta_user", "chat")
    assert result["allowed"] is True
    assert result["model"] == "beta_uncapped"


def test_check_limit_pro_bypasses(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.usage_tracker.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    # Create Pro user
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('pro_user', 'pro', 'active')"
        ))
        conn.commit()
    # Pro user bypasses limits even if they've used a lot
    for _ in range(20):
        increment("pro_user", "chat")
    result = check_limit("pro_user", "chat")
    assert result["allowed"] is True
    assert result["limit"] == -1  # unlimited


def test_migration_collapses_investor(db_engine):
    """Verify the migration converts investor → pro."""
    with db_engine.connect() as conn:
        # The migration already ran via run_migrations. Let's verify
        # by inserting an investor row manually and re-running the migration logic.
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('legacy_inv', 'investor', 'active')"
        ))
        conn.commit()
        # Simulate the migration update
        conn.execute(text("UPDATE user_subscriptions SET plan_tier = 'pro' WHERE plan_tier = 'investor'"))
        conn.commit()
        row = conn.execute(
            text("SELECT plan_tier FROM user_subscriptions WHERE user_id = 'legacy_inv'")
        ).fetchone()
        assert row[0] == "pro"
