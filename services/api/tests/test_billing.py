# tests/test_billing.py
"""
Tests for the billing engine (user_subscriptions, plan gating, trial activation).
No Stripe calls are made — all external Stripe interaction is tested separately.
"""
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.billing import (
    get_user_plan,
    is_plan_at_least,
    create_trial,
    _starter_plan,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test_billing.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# get_user_plan
# ---------------------------------------------------------------------------

def test_get_user_plan_no_record_returns_starter(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    result = get_user_plan("user_nobody")
    assert result["tier"] == "starter"
    assert result["status"] == "active"
    assert result["is_trial"] is False
    assert result["days_remaining"] is None


def test_get_user_plan_returns_correct_tier(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions (user_id, plan_tier, status)
            VALUES ('user_investor', 'investor', 'active')
        """))
        conn.commit()
    result = get_user_plan("user_investor")
    # Legacy 'investor' tier is normalized to 'pro' in the 2-tier model
    assert result["tier"] == "pro"
    assert result["status"] == "active"
    assert result["is_trial"] is False


def test_get_user_plan_trial_is_flagged(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions
                (user_id, plan_tier, status, trial_ends_at)
            VALUES ('user_trial', 'investor', 'trialing', '2099-12-31T00:00:00')
        """))
        conn.commit()
    result = get_user_plan("user_trial")
    assert result["tier"] == "pro"  # investor normalized to pro
    assert result["is_trial"] is True
    assert result["days_remaining"] is not None
    assert result["days_remaining"] > 0


def test_get_user_plan_expired_trial_days_remaining_zero(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions
                (user_id, plan_tier, status, trial_ends_at)
            VALUES ('user_expired', 'investor', 'trialing', '2020-01-01T00:00:00')
        """))
        conn.commit()
    result = get_user_plan("user_expired")
    assert result["days_remaining"] == 0


# ---------------------------------------------------------------------------
# is_plan_at_least
# ---------------------------------------------------------------------------

def test_is_plan_at_least_starter_passes_starter(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    assert is_plan_at_least("new_user", "starter") is True


def test_is_plan_at_least_starter_fails_pro(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    # new_user has no record → defaults to starter
    assert is_plan_at_least("new_user", "pro") is False


def test_is_plan_at_least_investor_maps_to_pro(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions (user_id, plan_tier, status)
            VALUES ('inv_user', 'investor', 'active')
        """))
        conn.commit()
    # investor == pro in 2-tier model
    assert is_plan_at_least("inv_user", "pro") is True
    assert is_plan_at_least("inv_user", "starter") is True


def test_is_plan_at_least_cancelled_treated_as_starter(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions (user_id, plan_tier, status)
            VALUES ('cancelled_user', 'pro', 'cancelled')
        """))
        conn.commit()
    # Was pro, now cancelled → treated as starter
    assert is_plan_at_least("cancelled_user", "pro") is False
    assert is_plan_at_least("cancelled_user", "starter") is True


def test_is_plan_at_least_pro_passes_all(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions (user_id, plan_tier, status)
            VALUES ('pro_user', 'pro', 'active')
        """))
        conn.commit()
    assert is_plan_at_least("pro_user", "starter") is True
    assert is_plan_at_least("pro_user", "investor") is True
    assert is_plan_at_least("pro_user", "pro") is True


# ---------------------------------------------------------------------------
# create_trial
# ---------------------------------------------------------------------------

def test_create_trial_inserts_record(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    result = create_trial("trial_user", tier="investor", days=14)
    assert result["ok"] is True
    assert result["tier"] == "pro"  # investor normalized to pro
    assert "trial_ends_at" in result

    # Verify persisted
    plan = get_user_plan("trial_user")
    assert plan["tier"] == "pro"
    assert plan["is_trial"] is True
    assert plan["days_remaining"] is not None
    assert plan["days_remaining"] > 0


def test_create_trial_upserts_existing_record(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    # First trial
    create_trial("upsert_user", tier="investor", days=14)
    # Upgrade to pro trial
    result = create_trial("upsert_user", tier="pro", days=7)
    assert result["ok"] is True

    plan = get_user_plan("upsert_user")
    assert plan["tier"] == "pro"
    assert plan["is_trial"] is True


def test_create_trial_days_remaining_correct(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    create_trial("days_user", tier="investor", days=14)
    plan = get_user_plan("days_user")
    # Should be 13 or 14 (depending on same-second execution)
    assert 13 <= plan["days_remaining"] <= 14


# ---------------------------------------------------------------------------
# checkout / portal — no Stripe key configured → graceful 503
# ---------------------------------------------------------------------------

def test_create_checkout_session_no_stripe_raises(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.settings",
                        type("S", (), {"STRIPE_SECRET_KEY": "", "STRIPE_INVESTOR_PRICE_ID": "",
                                       "STRIPE_PRO_PRICE_ID": "", "TRIAL_DAYS_INVESTOR": 14,
                                       "TRIAL_DAYS_PRO": 14})())
    from app.engines.billing import create_checkout_session
    with pytest.raises(RuntimeError, match="Stripe is not configured"):
        create_checkout_session("u", "investor", "http://ok", "http://cancel")


def test_get_billing_portal_no_stripe_raises(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.settings",
                        type("S", (), {"STRIPE_SECRET_KEY": ""})())
    from app.engines.billing import get_billing_portal_url
    with pytest.raises(RuntimeError, match="Stripe is not configured"):
        get_billing_portal_url("u", "http://return")


# ---------------------------------------------------------------------------
# Webhook handling
# ---------------------------------------------------------------------------

def test_handle_stripe_webhook_subscription_updated(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    from app.engines.billing import handle_stripe_webhook
    result = handle_stripe_webhook(
        "customer.subscription.updated",
        {
            "object": {
                "id": "sub_test",
                "customer": "cus_test",
                "status": "active",
                "current_period_end": 9999999999,
                "metadata": {"user_id": "webhook_user", "tier": "investor"},
            }
        },
    )
    assert result["ok"] is True
    assert result["action"] == "upserted"

    plan = get_user_plan("webhook_user")
    assert plan["tier"] == "pro"  # investor normalized to pro
    assert plan["status"] == "active"


def test_handle_stripe_webhook_subscription_deleted(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    # Insert a pro user first
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO user_subscriptions (user_id, plan_tier, status)
            VALUES ('cancel_user', 'pro', 'active')
        """))
        conn.commit()

    from app.engines.billing import handle_stripe_webhook
    result = handle_stripe_webhook(
        "customer.subscription.deleted",
        {"object": {"metadata": {"user_id": "cancel_user"}}},
    )
    assert result["ok"] is True
    assert result["action"] == "cancelled"

    plan = get_user_plan("cancel_user")
    assert plan["status"] == "cancelled"
    # Cancelled → gated as starter
    assert is_plan_at_least("cancel_user", "pro") is False


def test_handle_stripe_webhook_unknown_event_ignored(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.billing.get_engine", lambda: db_engine)
    from app.engines.billing import handle_stripe_webhook
    result = handle_stripe_webhook("payment_intent.succeeded", {"object": {}})
    assert result["ok"] is True
    assert result["action"] == "ignored"
