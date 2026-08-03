"""Growth/inflation regime dimensions are transparent and persisted."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.macro_regime import classify_growth_inflation, classify_regime, refresh_macro_regime
from app.migrations.runner import run_migrations

pytestmark = pytest.mark.unit


def test_expansion_with_low_inflation_is_goldilocks():
    result = classify_growth_inflation({
        "gdpnow": 2.0,
        "lei_yoy": 1.0,
        "payems_mom": 150.0,
        "retail_yoy": 3.0,
        "cpi_yoy": 1.8,
        "core_cpi_yoy": 1.9,
        "pce_yoy": 1.7,
        "t5yifr": 1.9,
    })

    assert result["growth_state"] == "expansion"
    assert result["inflation_state"] == "low"
    assert result["growth_inflation_regime"] == "goldilocks"
    assert result["confidence"] == 1.0
    assert result["unresolved_dimensions"] == []


def test_contraction_with_high_inflation_is_stagflation():
    result = classify_growth_inflation({
        "gdpnow": -1.0,
        "lei_yoy": -2.0,
        "payems_mom": -100.0,
        "retail_yoy": -2.0,
        "cpi_yoy": 4.0,
        "core_cpi_yoy": 3.5,
        "pce_yoy": 3.8,
        "t5yifr": 3.2,
    })

    assert result["growth_state"] == "contraction"
    assert result["inflation_state"] == "high"
    assert result["growth_inflation_regime"] == "stagflation"


def test_missing_dimensions_reduce_confidence_and_do_not_invent_state():
    result = classify_growth_inflation({"gdpnow": 1.0})

    assert result["growth_state"] == "expansion"
    assert result["inflation_state"] == "insufficient_data"
    assert result["growth_inflation_regime"] == "mixed"
    assert "inflation" in result["unresolved_dimensions"]
    assert result["confidence"] < 1.0


def test_classify_regime_keeps_cycle_label_and_adds_dimensions():
    result = classify_regime({
        "recproba": 10.0,
        "t10y2y": 0.5,
        "lei_yoy": 1.0,
        "hy_oas": 3.0,
        "gdpnow": 2.0,
        "cpi_yoy": 3.4,
        "core_cpi_yoy": 3.2,
        "pce_yoy": 3.1,
    })

    assert result["regime"] == "expansion"
    assert result["growth_inflation_regime"] == "reflation"
    assert result["regime_dimensions"]["growth_state"] == "expansion"


def test_refresh_persists_regime_dimensions(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'regime.db'}")
    run_migrations(engine=engine)

    from app.engines import macro_regime as mr
    from app.engines import macro_panel as mp

    monkeypatch.setattr("app.db.get_engine", lambda: engine)
    with engine.begin() as conn:
        for key, value in {
            "recproba": 10.0, "t10y2y": 0.5, "lei_yoy": 1.0,
            "hy_oas": 3.0, "gdpnow": 2.0, "cpi_yoy": 3.4,
            "core_cpi_yoy": 3.2, "pce_yoy": 3.1,
        }.items():
            mp._upsert_panel_row(conn, "2026-08-03", key, value, "test", "test")

    result = refresh_macro_regime()

    assert result["growth_inflation_regime"] == "reflation"
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT growth_state, inflation_state, regime_confidence, regime_dimensions "
            "FROM macro_regime")).one()
    assert row[0] == "expansion"
    assert row[1] == "high"
    assert float(row[2]) > 0
    assert "reflation" in row[3]
