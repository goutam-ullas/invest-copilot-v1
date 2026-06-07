"""Per-user API keys engine — create/verify/list/revoke + hash-only storage."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from app.migrations.runner import run_migrations
from app.engines import api_key_engine as ake


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(ake, "get_engine", lambda: eng)
    return eng


def test_migration_creates_table(db_engine):
    assert "user_api_keys" in inspect(db_engine).get_table_names()


def test_create_verify_roundtrip(db_engine):
    res = ake.create_key("u1", name="My CLI")
    assert res["ok"] and res["plaintext"].startswith("dwo_")
    assert res["prefix"] == res["plaintext"][:12]
    assert ake.verify_key(res["plaintext"]) == "u1"
    assert ake.verify_key("dwo_wrongwrongwrong") is None
    assert ake.verify_key("not_a_dawo_key") is None  # missing prefix → rejected before DB


def test_only_hash_stored_never_plaintext(db_engine):
    res = ake.create_key("u1")
    pt = res["plaintext"]
    with db_engine.connect() as c:
        rows = c.execute(text("SELECT key_hash FROM user_api_keys")).fetchall()
    assert rows and all(pt not in (r[0] or "") for r in rows)


def test_list_is_masked(db_engine):
    ake.create_key("u1", name="k")
    lst = ake.list_keys("u1")
    assert lst["ok"] and len(lst["keys"]) == 1
    k = lst["keys"][0]
    assert "plaintext" not in k and "key_hash" not in k
    assert k["prefix"].startswith("dwo_") and k["revoked"] is False


def test_revoke_then_verify_none(db_engine):
    res = ake.create_key("u1")
    assert ake.revoke_key("u1", res["key_id"])["revoked"] is True
    assert ake.verify_key(res["plaintext"]) is None  # revoked → no longer resolves
    # Can't revoke another user's key.
    other = ake.create_key("u2")
    assert ake.revoke_key("u1", other["key_id"])["revoked"] is False


def test_active_key_limit(db_engine, monkeypatch):
    monkeypatch.setattr(ake, "MAX_ACTIVE_KEYS", 2)
    assert ake.create_key("u9")["ok"]
    assert ake.create_key("u9")["ok"]
    third = ake.create_key("u9")
    assert third["ok"] is False and third["error"] == "key_limit_reached"
