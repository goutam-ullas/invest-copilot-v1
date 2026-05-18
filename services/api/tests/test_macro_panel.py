"""Smoke tests for macro_panel engine + migration."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_migration_creates_tables(db_engine):
    """Migration v20260518_0133 creates macro_panel, macro_regime,
    geopolitics_state."""
    with db_engine.connect() as conn:
        for table in ("macro_panel", "macro_regime", "geopolitics_state"):
            row = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
                {"t": table},
            ).fetchone()
            assert row is not None, f"{table} not created"


def test_macro_panel_upsert_idempotent(db_engine, monkeypatch):
    """Re-running an upsert with the same key updates the value, not duplicates."""
    from app.engines import macro_panel as mp

    monkeypatch.setattr(mp, "get_engine", lambda: db_engine, raising=False)
    with db_engine.connect() as conn:
        mp._upsert_panel_row(conn, "2026-05-18", "dgs10", 4.45, "fred", "rates")
        mp._upsert_panel_row(conn, "2026-05-18", "dgs10", 4.50, "fred", "rates")  # update
        conn.commit()
        rows = conn.execute(
            text("SELECT asof_date, indicator, value FROM macro_panel WHERE indicator='dgs10'")
        ).fetchall()
        assert len(rows) == 1
        assert float(rows[0][2]) == pytest.approx(4.50)


def test_value_from_transform_latest():
    from app.engines.macro_panel import _value_from_transform
    obs = [
        {"date": "2026-04-01", "value": 4.20},
        {"date": "2026-05-01", "value": 4.45},
    ]
    result = _value_from_transform(obs, "latest")
    assert result == ("2026-05-01", 4.45)


def test_value_from_transform_yoy():
    from app.engines.macro_panel import _value_from_transform
    obs = [
        {"date": "2025-05-01", "value": 100.0},
        {"date": "2025-08-01", "value": 102.0},
        {"date": "2025-11-01", "value": 103.0},
        {"date": "2026-05-01", "value": 110.0},  # +10% YoY vs 2025-05-01
    ]
    result = _value_from_transform(obs, "yoy_pct")
    assert result is not None
    assert result[0] == "2026-05-01"
    assert result[1] == pytest.approx(10.0, abs=0.1)


def test_get_latest_panel_empty(db_engine, monkeypatch):
    """With no rows, get_latest_panel returns {}."""
    from app.engines import macro_panel as mp

    with db_engine.connect() as conn:
        panel = mp.get_latest_panel(conn)
        assert panel == {}


def test_get_trend_insufficient_history(db_engine):
    """get_trend returns None when fewer than 2 points."""
    from app.engines import macro_panel as mp

    with db_engine.connect() as conn:
        mp._upsert_panel_row(conn, "2026-05-18", "dgs10", 4.45, "fred", "rates")
        conn.commit()
        result = mp.get_trend("dgs10", conn=conn)
        assert result is None
