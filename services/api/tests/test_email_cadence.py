"""Phase 3 — trial-email stage cadence + onboarding reminder."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.email_sender.get_engine", lambda: eng)
    # Stub the network send so tests don't hit Resend
    monkeypatch.setattr(
        "app.engines.email_sender._send",
        lambda to, subject, html: True,
    )
    return eng


def _seed_trialing(eng, user_id: str, email: str, days_until_end: float):
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days_until_end)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users (id, email, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :email, :ts, :ts, :ts)"
        ), {"id": user_id, "email": email, "ts": now.isoformat()})
        conn.execute(text(
            "INSERT INTO user_subscriptions "
            "  (user_id, plan_tier, status, trial_ends_at, created_at, updated_at) "
            "VALUES (:uid, 'pro', 'trialing', :ends, :ts, :ts)"
        ), {"uid": user_id, "ends": end.isoformat(), "ts": now.isoformat()})


def test_bucket_thresholds():
    from app.engines.email_sender import _bucket_for
    assert _bucket_for(None) is None
    assert _bucket_for(8) is None
    assert _bucket_for(7) == "7d"
    assert _bucket_for(5) == "7d"
    assert _bucket_for(3) == "3d"
    assert _bucket_for(1.5) == "3d"
    assert _bucket_for(1) == "1d"
    assert _bucket_for(0.5) == "1d"
    assert _bucket_for(0) == "expired"
    assert _bucket_for(-1) == "expired"


def test_first_pass_sends_7d_warning(db_engine):
    from app.engines.email_sender import check_trial_expiry_emails
    _seed_trialing(db_engine, "u1", "contact@example.com", days_until_end=6)
    res = check_trial_expiry_emails()
    assert res["ok"] is True
    assert res["emails_sent"] == 1
    with db_engine.connect() as conn:
        stage = conn.execute(text(
            "SELECT trial_email_last_stage FROM user_subscriptions WHERE user_id='u1'"
        )).scalar_one()
    assert stage == "7d"


def test_skips_user_already_at_higher_stage(db_engine):
    from app.engines.email_sender import check_trial_expiry_emails
    _seed_trialing(db_engine, "u2", "contact@example.com", days_until_end=2)
    # Mark already-sent at '3d' stage
    with db_engine.begin() as conn:
        conn.execute(text(
            "UPDATE user_subscriptions SET trial_email_last_stage='3d' WHERE user_id='u2'"
        ))
    res = check_trial_expiry_emails()
    # Days_left=2 maps to '3d' bucket; same rank as last_stage → no email.
    assert res["emails_sent"] == 0


def test_progresses_through_stages(db_engine):
    from app.engines.email_sender import check_trial_expiry_emails
    _seed_trialing(db_engine, "u3", "contact@example.com", days_until_end=2)
    # First call — sends '3d'
    assert check_trial_expiry_emails()["emails_sent"] == 1
    # Move trial_ends_at to 0.5 days from now
    with db_engine.begin() as conn:
        conn.execute(text(
            "UPDATE user_subscriptions "
            "SET trial_ends_at = :end WHERE user_id='u3'"
        ), {"end": (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()})
    # Second call — should send '1d'
    assert check_trial_expiry_emails()["emails_sent"] == 1
    with db_engine.connect() as conn:
        stage = conn.execute(text(
            "SELECT trial_email_last_stage FROM user_subscriptions WHERE user_id='u3'"
        )).scalar_one()
    assert stage == "1d"


def test_expired_stage_terminates(db_engine):
    from app.engines.email_sender import check_trial_expiry_emails
    _seed_trialing(db_engine, "u4", "contact@example.com", days_until_end=-1)
    assert check_trial_expiry_emails()["emails_sent"] == 1
    # Re-running should not double-send
    assert check_trial_expiry_emails()["emails_sent"] == 0


def test_onboarding_reminder_sends_once(db_engine):
    from app.engines.email_sender import check_onboarding_reminder_emails
    now = datetime.now(timezone.utc)
    long_ago = now - timedelta(hours=30)
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users "
            "  (id, email, onboarding_done, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :email, 0, :old, :old, :old)"
        ), {"id": "u5", "email": "contact@example.com", "old": long_ago.isoformat()})
    res = check_onboarding_reminder_emails()
    assert res["ok"] is True
    assert res["emails_sent"] == 1
    # Second run should be no-op
    assert check_onboarding_reminder_emails()["emails_sent"] == 0


def test_onboarding_reminder_skips_completed_users(db_engine):
    from app.engines.email_sender import check_onboarding_reminder_emails
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users "
            "  (id, email, onboarding_done, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :email, 1, :old, :old, :old)"
        ), {"id": "u6", "email": "contact@example.com", "old": long_ago})
    assert check_onboarding_reminder_emails()["emails_sent"] == 0


def test_onboarding_reminder_skips_recent_signups(db_engine):
    from app.engines.email_sender import check_onboarding_reminder_emails
    recent = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO app_users "
            "  (id, email, onboarding_done, created_at, updated_at, last_seen_at) "
            "VALUES (:id, :email, 0, :ts, :ts, :ts)"
        ), {"id": "u7", "email": "contact@example.com", "ts": recent})
    assert check_onboarding_reminder_emails()["emails_sent"] == 0
