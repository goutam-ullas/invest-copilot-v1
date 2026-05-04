"""Pre-beta legal review B5 — GDPR Article 20 data export."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.data_export.get_engine", lambda: eng)
    return eng


def _seed(eng, uid: str, email: str):
    now = datetime.now(timezone.utc).isoformat()
    # Per-user account_id keeps the (account_id, symbol) unique constraint happy
    # when multiple users seed the same symbol in one test.
    acct = f"MAIN_{uid}"
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users (id, email, country_code, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :em, 'US', :ts, :ts, :ts)"
        ), {"id": uid, "em": email, "ts": now})
        conn.execute(text(
            "INSERT INTO portfolio_positions (user_id, symbol, qty, avg_cost, mkt_value, account_id) "
            "VALUES (:uid, 'AAPL', 50, 150.0, 7500.0, :acct)"
        ), {"uid": uid, "acct": acct})
        conn.execute(text(
            "INSERT INTO user_subscriptions "
            "  (user_id, plan_tier, status, stripe_customer_id, created_at, updated_at) "
            "VALUES (:uid, 'pro', 'trialing', 'cus_REDACT_ME', :ts, :ts)"
        ), {"uid": uid, "ts": now})


def test_export_returns_user_profile(db_engine):
    from app.engines.data_export import export_user_data
    _seed(db_engine, "u-export", "contact@example.com")
    bundle = export_user_data("u-export")
    assert bundle["ok"] is True
    assert bundle["user_id"] == "u-export"
    assert bundle["profile"]["email"] == "contact@example.com"
    assert bundle["profile"]["country_code"] == "US"


def test_export_includes_owned_rows(db_engine):
    from app.engines.data_export import export_user_data
    _seed(db_engine, "u-export", "contact@example.com")
    bundle = export_user_data("u-export")
    positions = bundle["tables"]["portfolio_positions"]
    assert len(positions) == 1
    assert positions[0]["symbol"] == "AAPL"
    assert positions[0]["qty"] == 50


def test_export_redacts_credentials(db_engine):
    from app.engines.data_export import export_user_data
    _seed(db_engine, "u-export", "contact@example.com")
    bundle = export_user_data("u-export")
    sub = bundle["tables"]["user_subscriptions"][0]
    assert sub["stripe_customer_id"] == "[redacted]"
    assert sub["plan_tier"] == "pro"  # non-sensitive fields preserved


def test_export_isolated_per_user(db_engine):
    from app.engines.data_export import export_user_data
    _seed(db_engine, "alice", "contact@example.com")
    _seed(db_engine, "bob", "contact@example.com")
    alice_bundle = export_user_data("alice")
    bob_bundle = export_user_data("bob")
    assert alice_bundle["profile"]["email"] == "contact@example.com"
    assert bob_bundle["profile"]["email"] == "contact@example.com"
    assert len(alice_bundle["tables"]["portfolio_positions"]) == 1
    assert len(bob_bundle["tables"]["portfolio_positions"]) == 1
    # Cross-pollination check
    assert alice_bundle["profile"]["id"] == "alice"
    assert bob_bundle["profile"]["id"] == "bob"


def test_export_handles_empty_user_gracefully(db_engine):
    from app.engines.data_export import export_user_data
    bundle = export_user_data("nonexistent-user")
    assert bundle["ok"] is True
    assert bundle["profile"] is None
    # Tables should still be present, just empty.
    assert isinstance(bundle["tables"], dict)
    assert all(rows == [] for rows in bundle["tables"].values())
