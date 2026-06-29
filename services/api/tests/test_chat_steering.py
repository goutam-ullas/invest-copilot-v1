from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import chat_steering


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.chat_steering.get_engine", lambda: eng)
    return eng


def test_queue_and_drain_roundtrip(db_engine):
    assert chat_steering.queue_steer("u1", "s1", "weight the bear case more")["queued"] is True
    chat_steering.queue_steer("u1", "s1", "and check the 10-Q")
    drained = chat_steering.drain_steer("u1", "s1")
    assert drained == ["weight the bear case more", "and check the 10-Q"]  # oldest first
    # second drain returns nothing (all marked processed)
    assert chat_steering.drain_steer("u1", "s1") == []


def test_drain_is_scoped_to_user_and_stream(db_engine):
    chat_steering.queue_steer("u1", "s1", "for u1/s1")
    chat_steering.queue_steer("u2", "s1", "for u2/s1")
    chat_steering.queue_steer("u1", "s2", "for u1/s2")
    assert chat_steering.drain_steer("u1", "s1") == ["for u1/s1"]
    assert chat_steering.drain_steer("u2", "s1") == ["for u2/s1"]
    assert chat_steering.drain_steer("u1", "s2") == ["for u1/s2"]


def test_empty_and_missing_args(db_engine):
    assert chat_steering.queue_steer("", "s1", "x")["ok"] is False
    assert chat_steering.queue_steer("u1", "s1", "   ")["ok"] is False
    assert chat_steering.drain_steer("u1", "nope") == []
    assert chat_steering.drain_steer("", "") == []
