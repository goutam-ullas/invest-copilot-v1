"""M2.2 — research workspaces CRUD + migration."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect

from app.migrations.runner import run_migrations
from app.engines import workspace_engine as we


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    # workspace_engine binds get_engine at import time → patch the module ref.
    monkeypatch.setattr(we, "get_engine", lambda: eng)
    return eng


def test_migration_creates_table(db_engine):
    assert "research_workspaces" in inspect(db_engine).get_table_names()


def test_create_list_get(db_engine):
    r = we.create_workspace("u1", "NVDA deep dive", thesis_symbol="NVDA",
                            pinned_artifacts=[{"id": "a1", "tool": "get_la_verdict"}])
    assert r["ok"] and r["workspace_id"]
    wid = r["workspace_id"]

    lst = we.list_workspaces("u1")
    assert len(lst) == 1
    assert lst[0]["name"] == "NVDA deep dive"
    assert lst[0]["thesis_symbol"] == "NVDA"
    assert lst[0]["pinned_artifacts"] == [{"id": "a1", "tool": "get_la_verdict"}]

    got = we.get_workspace(wid, user_id="u1")
    assert got is not None and got["id"] == wid


def test_user_scoping(db_engine):
    wid = we.create_workspace("u1", "mine")["workspace_id"]
    # Another user can't read it when scoped.
    assert we.get_workspace(wid, user_id="u2") is None
    assert we.list_workspaces("u2") == []


def test_update_rename_and_pins(db_engine):
    wid = we.create_workspace("u1", "old name")["workspace_id"]
    we.update_workspace(wid, user_id="u1", name="new name",
                        pinned_artifacts=[{"id": "x"}, {"id": "y"}])
    got = we.get_workspace(wid, user_id="u1")
    assert got["name"] == "new name"
    assert len(got["pinned_artifacts"]) == 2


def test_pins_capped(db_engine, monkeypatch):
    monkeypatch.setattr(we, "MAX_PINNED_ARTIFACTS", 3)
    wid = we.create_workspace("u1", "w",
                              pinned_artifacts=[{"id": str(i)} for i in range(10)])["workspace_id"]
    got = we.get_workspace(wid, user_id="u1")
    assert len(got["pinned_artifacts"]) == 3


def test_delete_removes_from_list(db_engine):
    wid = we.create_workspace("u1", "temp")["workspace_id"]
    assert len(we.list_workspaces("u1")) == 1
    we.delete_workspace(wid, user_id="u1")
    assert we.list_workspaces("u1") == []


def test_disabled_flag(db_engine, monkeypatch):
    monkeypatch.setattr(we, "WORKSPACES_ENABLED", False)
    r = we.create_workspace("u1", "nope")
    assert r["ok"] and r.get("skipped")
