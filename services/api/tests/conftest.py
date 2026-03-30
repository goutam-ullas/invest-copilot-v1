# tests/conftest.py
"""Shared test fixtures for the Dawo backend test suite."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    """Create a fresh SQLite DB with all migrations applied.

    Also patches app.db.get_engine and app.migrations.runner.get_engine
    so that has_table() / require_table() use the test DB.
    """
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Patch the central get_engine so has_table / require_table use the test DB
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: eng)
    return eng
