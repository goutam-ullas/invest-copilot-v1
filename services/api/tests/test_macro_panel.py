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


# ── Region routing (PR 1 of global macro coverage) ────────────────


def test_rfr_indicator_for_region_us():
    from app.engines.macro_panel import rfr_indicator_for_region
    assert rfr_indicator_for_region("US") == "dgs10"


def test_rfr_indicator_for_region_uk_aliases():
    from app.engines.macro_panel import rfr_indicator_for_region
    assert rfr_indicator_for_region("GB") == "gb_10y_monthly"
    assert rfr_indicator_for_region("UK") == "gb_10y_monthly"


def test_rfr_indicator_for_region_eurozone_uses_bund():
    from app.engines.macro_panel import rfr_indicator_for_region
    for c in ["DE", "FR", "IT", "ES", "NL", "IE", "AT", "BE", "FI", "LU", "PT", "GR"]:
        assert rfr_indicator_for_region(c) == "de_10y_monthly", f"{c} should map to Bund"


def test_rfr_indicator_for_region_japan():
    from app.engines.macro_panel import rfr_indicator_for_region
    assert rfr_indicator_for_region("JP") == "jp_10y_monthly"


def test_rfr_indicator_for_region_unmapped_fallback_us():
    """Symbols with unknown/null country fall back to US — no regression."""
    from app.engines.macro_panel import rfr_indicator_for_region
    assert rfr_indicator_for_region(None) == "dgs10"
    assert rfr_indicator_for_region("") == "dgs10"
    assert rfr_indicator_for_region("CN") == "dgs10"
    assert rfr_indicator_for_region("XX") == "dgs10"


def test_erp_indicator_for_region():
    from app.engines.macro_panel import erp_indicator_for_region
    assert erp_indicator_for_region("US") == "bamlh0a0hym2"
    assert erp_indicator_for_region("DE") == "eu_hy_oas"
    assert erp_indicator_for_region("GB") == "eu_hy_oas"
    assert erp_indicator_for_region("JP") == "bamlh0a0hym2"  # JP has no clean FRED credit feed
    assert erp_indicator_for_region(None) == "bamlh0a0hym2"
