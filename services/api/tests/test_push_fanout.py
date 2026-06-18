import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
import app.engines.push_fanout as pf


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture(autouse=True)
def _wire(db_engine, monkeypatch):
    monkeypatch.setattr(pf, "get_engine", lambda: db_engine)


def test_register_and_list_token():
    assert pf.register_token("u1", "expo", "ExponentPushToken[abc]") is True
    toks = pf.list_tokens("u1")
    assert len(toks) == 1
    assert toks[0]["platform"] == "expo"
    assert toks[0]["token"] == "ExponentPushToken[abc]"


def test_register_invalid_platform_rejected():
    assert pf.register_token("u1", "carrier-pigeon", "x") is False
    assert pf.list_tokens("u1") == []


def test_register_blank_args_rejected():
    assert pf.register_token("", "expo", "x") is False
    assert pf.register_token("u1", "expo", "") is False


def test_reregister_is_idempotent_and_unrevokes():
    pf.register_token("u1", "expo", "tok")
    pf.revoke_token("u1", "tok")
    assert pf.list_tokens("u1") == []          # revoked → hidden
    pf.register_token("u1", "expo", "tok")      # re-register
    assert len(pf.list_tokens("u1")) == 1       # un-revoked, not duplicated


def test_revoke_token():
    pf.register_token("u1", "web", "{\"endpoint\":\"x\"}")
    assert pf.revoke_token("u1", "{\"endpoint\":\"x\"}") is True
    assert pf.list_tokens("u1") == []


def test_send_push_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(pf, "PUSH_FANOUT_ENABLED", False)
    pf.register_token("u1", "expo", "tok")
    res = pf.send_push("u1", {"title": "Hi", "body": "test"})
    assert res["ok"] is True
    assert res.get("skipped") is True
    assert res["sent"] == 0


def test_send_push_enabled_no_tokens(monkeypatch):
    monkeypatch.setattr(pf, "PUSH_FANOUT_ENABLED", True)
    res = pf.send_push("nobody", {"title": "Hi"})
    assert res["ok"] is True
    assert res["sent"] == 0
    assert res["total"] == 0


def test_fanout_pending_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(pf, "PUSH_FANOUT_ENABLED", False)
    res = pf.fanout_pending()
    assert res["ok"] is True
    assert res.get("skipped") is True
