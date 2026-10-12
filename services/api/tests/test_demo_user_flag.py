"""`app_users.is_demo` must actually be written, and read consistently.

Regression cover for 2026-07-30: the column existed since migration 0085 but was
never set, so on prod all 582 rows read `is_demo = false` while only 6 carried an
email. Every `COUNT(DISTINCT user_id)` overstated real usage by ~100x.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture(autouse=True)
def _clear_demo_cache():
    from app.core import demo_users
    demo_users.reset_cache()
    yield
    demo_users.reset_cache()


def _is_demo(eng, uid: str):
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT is_demo FROM app_users WHERE id = :id"), {"id": uid}
        ).fetchone()
    return None if row is None else bool(row[0])


def _seed_positions(eng, uid: str, account_id: str, symbols, source):
    with eng.begin() as conn:
        for sym in symbols:
            conn.execute(
                text(
                    "INSERT INTO portfolio_positions "
                    "(account_id, symbol, user_id, qty, avg_cost, mkt_value, source) "
                    "VALUES (:a, :s, :u, 10, 100, 1000, :src)"
                ),
                {"a": account_id, "s": sym, "u": uid, "src": source},
            )


# ---------------------------------------------------------------------------
# Write path
# ---------------------------------------------------------------------------

def test_demo_session_creates_account_flagged_as_demo(db_engine, monkeypatch):
    """The headline assertion: an account created by the demo flow is is_demo."""
    import dataclasses

    from app.routes import auth as auth_routes
    from app.core.config import settings
    from app.engines import demo_seeder

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr(demo_seeder, "get_engine", lambda: db_engine)
    monkeypatch.setattr(demo_seeder, "DEMO_MODE_ENABLED", True)
    # Settings is a frozen dataclass — swap the module's reference for a copy.
    monkeypatch.setattr(
        auth_routes,
        "settings",
        dataclasses.replace(
            settings, DEMO_MODE_ENABLED=True, SUPABASE_JWT_SECRET="test-secret"
        ),
    )

    result = auth_routes.demo_session()

    assert result["is_demo"] is True
    uid = result["user_id"]
    assert _is_demo(db_engine, uid) is True

    # The row must not push the demo into onboarding: _touch_user's conflict
    # clause is COALESCE(existing, TRUE), so a FALSE written here would stick.
    with db_engine.connect() as conn:
        done = conn.execute(
            text("SELECT onboarding_done FROM app_users WHERE id = :id"), {"id": uid}
        ).scalar()
    assert bool(done) is True


def test_demo_session_does_not_open_an_incomplete_sample(db_engine, monkeypatch):
    import dataclasses

    from fastapi import HTTPException

    from app.routes import auth as auth_routes
    from app.core.config import settings
    from app.engines import demo_seeder

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        auth_routes,
        "settings",
        dataclasses.replace(
            settings, DEMO_MODE_ENABLED=True, SUPABASE_JWT_SECRET="test-secret"
        ),
    )
    monkeypatch.setattr(
        demo_seeder,
        "seed_demo_portfolio",
        lambda _user_id: {"ok": False, "error": "lot coverage incomplete"},
    )

    with pytest.raises(HTTPException) as exc:
        auth_routes.demo_session()

    assert exc.value.status_code == 503
    assert "temporarily unavailable" in str(exc.value.detail)


def test_touch_user_persists_demo_claim(db_engine, monkeypatch):
    """A demo session that reaches /auth/me before (or instead of) the route
    write still gets flagged — this is the path that created the 576 rows."""
    from app.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    auth_routes._touch_user("demo-uuid-1", None, is_demo=True)
    assert _is_demo(db_engine, "demo-uuid-1") is True


def test_touch_user_leaves_real_accounts_unflagged(db_engine, monkeypatch):
    from app.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.email_sender.send_welcome_email", lambda *a, **k: None
    )
    monkeypatch.setattr("app.engines.billing.grant_default_pro", lambda *a, **k: None)

    auth_routes._touch_user("real-user-1", "contact@example.com")
    assert _is_demo(db_engine, "real-user-1") is False


def test_demo_flag_is_sticky_across_touches(db_engine, monkeypatch):
    """A demo UUID is ephemeral and never re-issued, so once demo always demo —
    a later touch without the claim must not silently launder it into a user."""
    from app.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.billing.grant_default_pro", lambda *a, **k: None)

    auth_routes._touch_user("demo-uuid-2", None, is_demo=True)
    auth_routes._touch_user("demo-uuid-2", None, is_demo=False)
    assert _is_demo(db_engine, "demo-uuid-2") is True


def test_demo_touch_skips_default_pro_grant(db_engine, monkeypatch):
    """The grant is what left ~28 orphan user_subscriptions rows on prod."""
    from app.routes import auth as auth_routes

    granted: list[str] = []
    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.billing.grant_default_pro", lambda uid: granted.append(uid)
    )

    auth_routes._touch_user("demo-uuid-3", None, is_demo=True)
    assert granted == []

    auth_routes._touch_user("real-user-2", None, is_demo=False)
    assert granted == ["real-user-2"]


def test_backfill_app_users_infers_demo_from_positions(db_engine, monkeypatch):
    """`backfill_app_users` inserts email-less rows for position holders — it
    is where 268 of the unflagged rows came from. Demo-ness is derivable from
    the seeder's own `source='demo'` / `DEMO-` account, so carry it through."""
    from app.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "get_engine", lambda: db_engine)
    _seed_positions(db_engine, "demo-holder", "DEMO-abcd1234", ["AAPL", "MSFT"], "demo")
    _seed_positions(db_engine, "real-holder", "primary", ["TFM"], None)

    result = auth_routes.backfill_app_users()

    assert result["ok"] is True
    assert _is_demo(db_engine, "demo-holder") is True
    assert _is_demo(db_engine, "real-holder") is False


# ---------------------------------------------------------------------------
# Backfill migration
# ---------------------------------------------------------------------------

def test_backfill_migration_requires_positive_demo_evidence(db_engine):
    """The email-null heuristic alone is wrong: prod has an email-less row
    holding a hand-entered `primary` position. Only rows with seeder-written
    positions flip; everything else is left exactly as it was."""
    from app.migrations.versions import v20260730_0233_backfill_demo_user_flag as mig

    _seed_positions(db_engine, "u-demo", "DEMO-11112222", ["AAPL"], "demo")
    _seed_positions(db_engine, "u-real-noemail", "primary", ["TFM"], None)
    _seed_positions(db_engine, "u-real-email", "primary", ["AAPL"], None)

    with db_engine.begin() as conn:
        for uid, email in [
            ("u-demo", None),
            ("u-real-noemail", None),
            ("u-real-email", "contact@example.com"),
            ("u-no-positions", None),
        ]:
            conn.execute(
                text("INSERT INTO app_users (id, email, is_demo) VALUES (:i, :e, 0)"),
                {"i": uid, "e": email},
            )

    with db_engine.begin() as conn:
        mig.upgrade(conn)

    assert _is_demo(db_engine, "u-demo") is True
    assert _is_demo(db_engine, "u-real-noemail") is False
    assert _is_demo(db_engine, "u-real-email") is False
    assert _is_demo(db_engine, "u-no-positions") is False

    # Reversible — nothing is deleted and downgrade restores the prior state.
    with db_engine.begin() as conn:
        mig.downgrade(conn)
    assert _is_demo(db_engine, "u-demo") is False


# ---------------------------------------------------------------------------
# Read side
# ---------------------------------------------------------------------------

def test_demo_users_helper_reads_and_filters(db_engine, monkeypatch):
    from app.core import demo_users

    monkeypatch.setattr(demo_users, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('d1', 1)"))
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('r1', 0)"))

    assert demo_users.is_demo_user("d1") is True
    assert demo_users.is_demo_user("r1") is False
    assert demo_users.is_demo_user(None) is False
    assert demo_users.filter_out_demo_users(["d1", "r1", "unknown"]) == ["r1", "unknown"]

    # A session minted after the cache warmed must be visible immediately —
    # otherwise it would be quota-capped as a Starter for a whole TTL.
    demo_users.mark_demo("d-new")
    assert demo_users.is_demo_user("d-new") is True


def test_demo_exclusion_can_be_switched_off(db_engine, monkeypatch):
    """Env escape hatch: restore the pre-fix counting behaviour without a deploy."""
    from app.core import demo_users

    monkeypatch.setattr(demo_users, "get_engine", lambda: db_engine)
    monkeypatch.setattr(demo_users, "DEMO_USER_EXCLUSION_ENABLED", False)
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('d2', 1)"))

    assert demo_users.is_demo_user("d2") is False
    assert demo_users.not_demo_clause("au") == "1=1"
    assert demo_users.not_demo_subquery("pp.user_id") == "1=1"


def test_not_demo_subquery_excludes_demo_holders(db_engine, monkeypatch):
    """The SQL fragment the counting paths interpolate must actually filter."""
    from app.core import demo_users

    monkeypatch.setattr(demo_users, "get_engine", lambda: db_engine)
    _seed_positions(db_engine, "d3", "DEMO-99998888", ["AAPL"], "demo")
    _seed_positions(db_engine, "r3", "primary", ["AAPL"], None)
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('d3', 1)"))
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('r3', 0)"))

    sql = (
        "SELECT COUNT(DISTINCT pp.user_id) FROM portfolio_positions pp "
        f"WHERE pp.symbol = 'AAPL' AND {demo_users.not_demo_subquery('pp.user_id')}"
    )
    with db_engine.connect() as conn:
        assert conn.execute(text(sql)).scalar() == 1


def test_demo_reads_as_pro_without_a_subscription_row(db_engine, monkeypatch):
    """Removing the default-Pro grant must not downgrade the demo experience.

    Dozens of Pro gates (copilot deep tools, analysis_eligibility, coverage
    caps, usage quotas) only have a user_id, so they all route through
    `get_user_plan` rather than the JWT bypass in `require_plan`.
    """
    from app.core import demo_users
    from app.engines import billing, usage_tracker

    monkeypatch.setattr(demo_users, "get_engine", lambda: db_engine)
    monkeypatch.setattr(billing, "get_engine", lambda: db_engine)
    monkeypatch.setattr(usage_tracker, "get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('d4', 1)"))
        conn.execute(text("INSERT INTO app_users (id, is_demo) VALUES ('r4', 0)"))

    assert billing.get_user_plan("d4")["tier"] == "pro"
    assert billing.is_plan_at_least("d4", "pro") is True
    # A real account with no subscription row is still Starter.
    assert billing.get_user_plan("r4")["tier"] == "starter"
    assert billing.is_plan_at_least("r4", "pro") is False

    # ...so the daily quota bypass follows without a second demo check.
    assert usage_tracker.check_limit("d4", "chat")["limit"] == -1
    assert usage_tracker.check_limit("r4", "chat")["limit"] != -1
