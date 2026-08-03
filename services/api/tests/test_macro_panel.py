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


def test_get_latest_panel_can_include_vintage_freshness_and_trend(db_engine):
    from app.engines import macro_panel as mp

    with db_engine.begin() as conn:
        mp._upsert_panel_row(conn, "2026-04-01", "cpi_yoy", 3.5, "fred", "inflation")
        mp._upsert_panel_row(conn, "2026-07-01", "cpi_yoy", 3.0, "fred", "inflation")

    with db_engine.connect() as conn:
        panel = mp.get_latest_panel(
            conn, include_metadata=True, reference_date="2026-08-03"
        )

    meta = panel["_indicator_meta"]["cpi_yoy"]
    assert panel["cpi_yoy"] == pytest.approx(3.0)
    assert meta["asof_date"] == "2026-07-01"
    assert meta["prior_asof_date"] == "2026-04-01"
    assert meta["direction"] == "falling"
    assert meta["acceleration_direction"] == "insufficient_data"
    assert meta["fresh"] is True
    assert meta["age_days"] == 33


def test_regime_metadata_derives_accelerating_and_decelerating_signals(db_engine):
    from app.engines import macro_panel as mp

    with db_engine.begin() as conn:
        for asof, cpi, core in (
            ("2026-01-01", 3.0, 2.0),
            ("2026-04-01", 3.2, 3.0),
            ("2026-07-01", 3.8, 3.2),
        ):
            mp._upsert_panel_row(conn, asof, "cpi_yoy", cpi, "fred", "inflation")
            mp._upsert_panel_row(conn, asof, "core_cpi_yoy", core, "fred", "inflation")

    with db_engine.connect() as conn:
        panel = mp.get_latest_panel(
            conn, include_metadata=True, reference_date="2026-08-03"
        )

    cpi = panel["_indicator_meta"]["cpi_yoy"]
    core = panel["_indicator_meta"]["core_cpi_yoy"]
    assert cpi["acceleration"] == pytest.approx(0.4)
    assert cpi["acceleration_direction"] == "accelerating"
    assert core["acceleration"] == pytest.approx(-0.8)
    assert core["acceleration_direction"] == "decelerating"


def test_regime_metadata_acceleration_requires_three_spaced_observations(db_engine):
    from app.engines import macro_panel as mp

    with db_engine.begin() as conn:
        mp._upsert_panel_row(conn, "2026-05-01", "pce_yoy", 2.8, "fred", "inflation")
        mp._upsert_panel_row(conn, "2026-07-01", "pce_yoy", 3.0, "fred", "inflation")

    with db_engine.connect() as conn:
        panel = mp.get_latest_panel(
            conn, include_metadata=True, reference_date="2026-08-03"
        )

    meta = panel["_indicator_meta"]["pce_yoy"]
    assert meta["acceleration"] is None
    assert meta["acceleration_direction"] == "insufficient_data"


def test_regime_metadata_marks_old_indicator_stale(db_engine):
    from app.engines import macro_panel as mp

    with db_engine.begin() as conn:
        mp._upsert_panel_row(conn, "2025-01-01", "t5yifr", 2.5, "fred", "inflation")
        mp._upsert_panel_row(conn, "2025-02-01", "t5yifr", 2.7, "fred", "inflation")

    with db_engine.connect() as conn:
        panel = mp.get_latest_panel(
            conn, include_metadata=True, reference_date="2026-08-03"
        )

    meta = panel["_indicator_meta"]["t5yifr"]
    assert meta["fresh"] is False
    assert meta["freshness_score"] == 0.0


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
