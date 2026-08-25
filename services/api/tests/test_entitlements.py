"""Pricing v2: thinking is free, remembering is paid.

Every test runs the same question in both flag states, because the whole
safety property of this change is that `PRICING_V2_ENABLED=0` leaves today's
behaviour exactly as it was. A test that only exercises the new model would
not notice the flag silently changing the old one.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import entitlements
from app.migrations.runner import run_migrations

USER = "user-ent-1"


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'ent.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(entitlements, "get_engine", lambda: eng)
    return eng


@pytest.fixture
def v2(monkeypatch):
    monkeypatch.setenv("PRICING_V2_ENABLED", "1")


@pytest.fixture
def free_tier(monkeypatch):
    """A signed-in user with no subscription."""
    monkeypatch.setattr(entitlements, "_is_pro", lambda uid: False)


def _hold(eng, symbol, user=USER, resolved=None):
    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO examined_conviction "
                "(user_id, symbol, region, stance_action, reason, resolved_outcome) "
                "VALUES (:u, :s, 'us', 'hold', 'because', :r)"
            ),
            {"u": user, "s": symbol, "r": resolved},
        )
        conn.commit()


# --- the flag ----------------------------------------------------------------

def test_flag_defaults_off(monkeypatch):
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    assert entitlements.pricing_v2_enabled() is False


def test_with_the_flag_off_nothing_is_limited(db, free_tier, monkeypatch):
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    for i in range(50):
        _hold(db, f"SYM{i}")
    assert entitlements.can_author_conviction(USER, "NEW")["allowed"] is True
    assert entitlements.conviction_capacity(USER)["capacity"] is None


def test_with_the_flag_off_every_paid_feature_is_open(monkeypatch):
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    for feature in entitlements.PAID_FEATURES:
        assert entitlements.has_feature(USER, feature) is True


# --- capacity ----------------------------------------------------------------

def test_free_tier_carries_a_bounded_number_of_positions(db, v2, free_tier, monkeypatch):
    monkeypatch.setattr(entitlements, "FREE_CONVICTION_POSITIONS", 3)
    for sym in ("AAA", "BBB"):
        _hold(db, sym)
    state = entitlements.conviction_capacity(USER)
    assert state["held"] == 2
    assert state["remaining"] == 1
    assert state["at_capacity"] is False
    assert entitlements.can_author_conviction(USER, "CCC")["allowed"] is True

    _hold(db, "CCC")
    assert entitlements.conviction_capacity(USER)["at_capacity"] is True
    refused = entitlements.can_author_conviction(USER, "DDD")
    assert refused["allowed"] is False
    assert refused["reason"] == "conviction_capacity_reached"


def test_a_name_already_in_the_record_is_never_refused(db, v2, free_tier, monkeypatch):
    """Capacity limits how many you carry, not whether you may change your mind.

    Being at the limit must not lock someone out of their own file — that turns
    a limit into a hostage, and it is the one behaviour that would make the
    record worth less the more you rely on it.
    """
    monkeypatch.setattr(entitlements, "FREE_CONVICTION_POSITIONS", 2)
    _hold(db, "AAA")
    _hold(db, "BBB")
    assert entitlements.conviction_capacity(USER)["at_capacity"] is True

    revised = entitlements.can_author_conviction(USER, "AAA")
    assert revised["allowed"] is True
    assert revised["already_held"] is True


def test_resolved_convictions_do_not_count_against_you(db, v2, free_tier, monkeypatch):
    """Charging for the size of someone's past would make the record a liability."""
    monkeypatch.setattr(entitlements, "FREE_CONVICTION_POSITIONS", 2)
    _hold(db, "OLD1", resolved="right")
    _hold(db, "OLD2", resolved="wrong")
    _hold(db, "LIVE")
    state = entitlements.conviction_capacity(USER)
    assert state["held"] == 1
    assert entitlements.can_author_conviction(USER, "NEXT")["allowed"] is True


def test_one_users_record_does_not_fill_anothers(db, v2, free_tier, monkeypatch):
    monkeypatch.setattr(entitlements, "FREE_CONVICTION_POSITIONS", 1)
    _hold(db, "AAA", user="someone-else")
    assert entitlements.conviction_capacity(USER)["held"] == 0


def test_paying_removes_the_cap(db, v2, monkeypatch):
    monkeypatch.setattr(entitlements, "_is_pro", lambda uid: True)
    monkeypatch.setattr(entitlements, "FREE_CONVICTION_POSITIONS", 1)
    for sym in ("AAA", "BBB", "CCC"):
        _hold(db, sym)
    state = entitlements.conviction_capacity(USER)
    assert state["capacity"] is None
    assert state["at_capacity"] is False
    assert entitlements.can_author_conviction(USER, "DDD")["allowed"] is True


# --- failing open ------------------------------------------------------------

def test_a_broken_count_never_refuses(v2, free_tier, monkeypatch):
    monkeypatch.setattr(entitlements, "conviction_positions_held", lambda uid: None)
    assert entitlements.can_author_conviction(USER, "AAA")["allowed"] is True


def test_a_broken_billing_check_reads_as_paid(db, v2, monkeypatch):
    """Never block a paying-or-not user because the billing system fell over."""
    def boom(uid, tier):
        raise RuntimeError("billing down")
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", boom)
    assert entitlements._is_pro(USER) is True


# --- the seam ----------------------------------------------------------------

def test_the_paid_side_is_the_work_with_no_free_substitute(v2, free_tier):
    for feature in ("transition_path", "policy_statement", "portfolio_tax", "exports"):
        assert entitlements.has_feature(USER, feature) is False
    for feature in ("transition_path", "policy_statement"):
        assert entitlements.has_feature("anyone", feature) is False


def test_the_shelf_is_not_paid(v2, free_tier):
    """Keeping what you built is the reward for making an account.

    Charging for it would put a paywall exactly at the moment the flow asks
    someone to commit, which is the wall this model exists to remove.
    """
    assert "saved_mixes" not in entitlements.PAID_FEATURES
    assert entitlements.has_feature(USER, "saved_mixes") is True


def test_anonymous_callers_reach_no_paid_feature(v2):
    for feature in entitlements.PAID_FEATURES:
        assert entitlements.has_feature(None, feature) is False


def test_summary_tells_an_anonymous_visitor_what_is_open(v2):
    out = entitlements.summary(None)
    assert out["pricing_v2"] is True
    assert out["authenticated"] is False
    assert out["anonymous_access"] == "lab"


def test_summary_is_quiet_when_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    assert entitlements.summary(USER) == {"ok": True, "pricing_v2": False}


# --- the daily quotas --------------------------------------------------------

def test_v2_removes_the_daily_caps(v2, monkeypatch):
    """Rate-limiting research rate-limits the act the north star counts."""
    from app.engines import usage_tracker
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, t: False)
    for feature in ("chat", "research"):
        out = usage_tracker.check_limit(USER, feature)
        assert out["allowed"] is True
        assert out.get("model") == "v2_breadth"


def test_v1_keeps_the_daily_caps(monkeypatch):
    from app.engines import usage_tracker
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, t: False)
    monkeypatch.setattr(usage_tracker, "get_usage",
                        lambda uid: {"chat_count": 99, "research_count": 99})
    assert usage_tracker.check_limit(USER, "chat")["allowed"] is False


# --- the gates actually move -------------------------------------------------
#
# The two tests below are the revenue change. Everything above describes the
# model; these assert that a request for stock research stops being refused and
# a request for the transition path starts being refused, which is the whole
# point of the exercise.

import fastapi
import pytest as _pytest

from app.core import user_scope


@pytest.fixture
def gating_on():
    assert user_scope.settings.PLAN_GATING_ENABLED, (
        "these tests assert gate behaviour; with plan gating off they would "
        "pass by letting everything through"
    )


@pytest.fixture
def not_subscribed(monkeypatch):
    monkeypatch.setattr(
        "app.engines.billing.get_user_plan",
        lambda uid: {"tier": "starter", "status": "active"},
    )


def _call(dep, user="u1", auth=None):
    return dep(user_id=user, authorization=auth)


def test_research_is_paid_under_v1_and_free_under_v2(
    gating_on, not_subscribed, monkeypatch
):
    gate = user_scope.require_plan("pro", v2_free=True)

    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    with _pytest.raises(fastapi.HTTPException) as exc:
        _call(gate)
    assert exc.value.status_code == 403

    monkeypatch.setenv("PRICING_V2_ENABLED", "1")
    assert _call(gate) == "u1"


def test_a_gate_without_v2_free_stays_paid_in_both_models(
    gating_on, not_subscribed, monkeypatch
):
    """Exports and portfolio tax must not be freed by the flag."""
    gate = user_scope.require_plan("pro")
    for flag in ("0", "1"):
        monkeypatch.setenv("PRICING_V2_ENABLED", flag)
        with _pytest.raises(fastapi.HTTPException):
            _call(gate)


def test_the_transition_path_is_free_under_v1_and_paid_under_v2(monkeypatch):
    from app.routes import transition

    monkeypatch.setattr(entitlements, "_is_pro", lambda uid: False)

    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    transition._require_feature("u1", "transition_path")  # no raise

    monkeypatch.setenv("PRICING_V2_ENABLED", "1")
    with _pytest.raises(fastapi.HTTPException) as exc:
        transition._require_feature("u1", "transition_path")
    assert exc.value.status_code == 403
    assert exc.value.detail["detail"] == "upgrade_required"
    assert exc.value.detail["feature"] == "transition_path"


def test_a_subscriber_still_reaches_the_path_under_v2(monkeypatch):
    from app.routes import transition
    monkeypatch.setenv("PRICING_V2_ENABLED", "1")
    monkeypatch.setattr(entitlements, "_is_pro", lambda uid: True)
    transition._require_feature("u1", "transition_path")  # no raise


def test_demo_is_full_pro_under_v1_and_free_tier_under_v2(monkeypatch):
    """Signing up must never be a downgrade from the demo."""
    monkeypatch.delenv("PRICING_V2_ENABLED", raising=False)
    assert user_scope._demo_reads_as_free() is False
    monkeypatch.setenv("PRICING_V2_ENABLED", "1")
    assert user_scope._demo_reads_as_free() is True
