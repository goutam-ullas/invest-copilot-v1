"""Beta access model: everything free, one line — anonymous vs account.

These tests exist mostly to stop the line drifting. The failure mode worth
guarding is not someone being over-charged (nothing costs anything during
beta) — it is a surface quietly becoming account-only when it did not need to
be, which turns a product someone could try into one they have to join.
"""
from __future__ import annotations

import fastapi
import pytest
from sqlalchemy import create_engine, text

from app.core import user_scope
from app.engines import entitlements as E
from app.migrations.runner import run_migrations

USER = "user-ent-1"


@pytest.fixture
def db(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'ent.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(E, "get_engine", lambda: eng)
    return eng


@pytest.fixture(autouse=True)
def beta_on(monkeypatch):
    monkeypatch.delenv("BETA_ALL_FREE", raising=False)       # defaults on
    monkeypatch.delenv("ACCOUNT_MODEL_ENABLED", raising=False)


# --- the default ---------------------------------------------------------

def test_beta_is_on_by_default():
    """The landing page has promised "free during beta" all along; the code
    should agree with it rather than contradict it."""
    assert E.beta_all_free() is True


# --- what works with no account ------------------------------------------

def test_the_lab_needs_no_account(db):
    for feature in ("lab", "frontier", "glossary"):
        assert E.has_feature(None, feature) is True
        assert E.requires_account(feature) is False


def test_the_anonymous_set_is_exactly_what_the_routes_actually_serve(db):
    """This file must not claim a capability the routes refuse.

    Verified by probing a running server: /transition/lab/* and
    /transition/frontier* answer 200 with no Authorization header, while
    /engines/analyst/research and /engines/analyst/latest answer 401. If an
    entry is added here, open the matching route in the same change.
    """
    assert set(E.ANONYMOUS_FEATURES) == {"lab", "frontier", "glossary"}


def test_anonymous_cannot_reach_anything_that_is_yours(db):
    for feature in ("plans", "portfolio", "conviction", "transition_path",
                    "policy_statement", "saved_mixes", "portfolio_tax"):
        assert E.has_feature(None, feature) is False
        assert E.requires_account(feature) is True


def test_reading_a_brief_needs_an_account(db):
    """The most expensive thing here to produce, and an open endpoint serving
    it is a scraping target with nobody to hold responsible."""
    assert E.has_feature(None, "research") is False
    assert E.has_feature(USER, "research") is True


# --- what an account gives ------------------------------------------------

def test_signing_in_unlocks_everything_during_beta(db):
    for feature in {*E.ANONYMOUS_FEATURES, *E.ACCOUNT_FEATURES}:
        assert E.has_feature(USER, feature) is True, feature


def test_no_plan_check_happens_during_beta(db, monkeypatch):
    """A billing lookup during beta would be a bug — nothing depends on tier."""
    def boom(uid):
        raise AssertionError("billing must not be consulted during beta")
    monkeypatch.setattr(E, "_is_pro", boom)
    for feature in E.ACCOUNT_FEATURES:
        assert E.has_feature(USER, feature) is True


def test_the_email_is_asked_for_exactly_one_reason(db):
    """Everything else would work with an anonymous local identity. Being told
    when a thesis comes under pressure is the thing that needs an address."""
    assert E.EMAIL_REQUIRED_FOR == "revisit_alerts"
    assert E.EMAIL_REQUIRED_FOR in E.ACCOUNT_FEATURES
    why = E.feature_denial(E.EMAIL_REQUIRED_FOR)["why"]
    assert "send" in why


# --- nothing is capped ----------------------------------------------------

def test_conviction_is_never_capped_during_beta(db):
    with db.connect() as conn:
        for i in range(40):
            conn.execute(
                text(
                    "INSERT INTO examined_conviction "
                    "(user_id, symbol, region, stance_action, reason) "
                    "VALUES (:u, :s, 'us', 'hold', 'because')"
                ),
                {"u": USER, "s": f"SYM{i}"},
            )
        conn.commit()
    state = E.conviction_capacity(USER)
    assert state["capacity"] is None
    assert state["at_capacity"] is False
    assert state["held"] == 40
    assert E.can_author_conviction(USER, "ANOTHER")["allowed"] is True


# --- the refusal reads as an invitation, not a wall -----------------------

def test_the_refusal_says_it_is_free(db):
    denial = E.feature_denial("transition_path")
    assert denial["detail"] == "account_required"
    assert denial["free"] is True
    assert denial["signup_url"] == "/signup"
    assert "tax" in denial["what_it_is"]


def test_nothing_says_upgrade(db):
    """During beta there is nothing to upgrade to, so nothing should say so."""
    for feature in E.ACCOUNT_FEATURES:
        blob = repr(E.feature_denial(feature)).lower()
        assert "upgrade" not in blob
        assert "pro" not in blob.replace("prospectus", "")


# --- the gates ------------------------------------------------------------

def test_every_plan_gate_passes_for_a_signed_in_user(monkeypatch):
    """44 endpoints carried require_plan("pro"). During beta all of them are
    open to anyone signed in — including exports and portfolio tax."""
    monkeypatch.setattr(
        "app.engines.billing.get_user_plan",
        lambda uid: {"tier": "starter", "status": "active"},
    )
    for gate in (user_scope.require_plan("pro"),
                 user_scope.require_plan("pro", v2_free=True)):
        assert gate(user_id="u1", authorization=None) == "u1"


def test_turning_beta_off_restores_plan_gating(monkeypatch):
    """The paid scaffolding is inert, not deleted — beta has to be able to end."""
    monkeypatch.setenv("BETA_ALL_FREE", "0")
    monkeypatch.setattr(
        "app.engines.billing.get_user_plan",
        lambda uid: {"tier": "starter", "status": "active"},
    )
    gate = user_scope.require_plan("pro")
    with pytest.raises(fastapi.HTTPException) as exc:
        gate(user_id="u1", authorization=None)
    assert exc.value.status_code == 403


def test_the_transition_path_needs_an_account_not_a_plan():
    from app.routes import transition
    transition._require_feature("u1", "transition_path")  # signed in → fine
    with pytest.raises(fastapi.HTTPException) as exc:
        transition._require_feature(None, "transition_path")
    assert exc.value.status_code == 403
    assert exc.value.detail["detail"] == "account_required"
    assert exc.value.detail["free"] is True


# --- summary --------------------------------------------------------------

def test_summary_describes_the_line_to_a_stranger(db):
    out = E.summary(None)
    assert out["everything_free"] is True
    assert out["authenticated"] is False
    assert "lab" in out["anonymous_features"]
    assert out["available"]["lab"] is True
    assert out["available"]["transition_path"] is False


def test_summary_for_a_member_opens_everything(db):
    out = E.summary(USER)
    assert out["authenticated"] is True
    assert all(out["available"].values())


# --- the daily quotas -----------------------------------------------------

def test_no_daily_caps_during_beta(monkeypatch):
    from app.engines import usage_tracker
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, t: False)
    for feature in ("chat", "research"):
        assert usage_tracker.check_limit(USER, feature)["allowed"] is True
