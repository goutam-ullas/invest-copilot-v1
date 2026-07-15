"""Tests for the productionized macro-factor tilt engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_factor_tilt as mft


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def test_migration_creates_table(db_engine):
    with db_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM macro_factor_tilt")).scalar()
    assert n == 0


def test_disabled_skips(db_engine, monkeypatch):
    monkeypatch.setattr(mft, "MACRO_FACTOR_TILT_ENABLED", False)
    out = mft.run_macro_factor_tilt(symbols=["AAPL"])
    assert out["ok"] and out.get("skipped")


def test_fetch_missing_returns_none(db_engine, monkeypatch):
    monkeypatch.setattr(mft, "get_engine", lambda: db_engine)
    assert mft.fetch_macro_factor_tilt("AAPL") is None


def test_factors_prod_drops_vix():
    assert "vol" not in mft._factors_prod()
    assert "rate_10y" in mft._factors_prod()


def test_run_defensive_on_error(db_engine, monkeypatch):
    # force get_engine to blow up mid-run -> must return ok:False, never raise
    monkeypatch.setattr(mft, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    out = mft.run_macro_factor_tilt(symbols=["AAPL"])
    assert out["ok"] is False and "error" in out
