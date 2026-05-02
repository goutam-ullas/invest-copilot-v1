# services/api/tests/test_scenario_stress_macro_context.py
"""Phase 3 — `_load_macro_scenarios` tests for run_scenario_stress.

Asserts that bull/base/bear macro context blocks are derived correctly
from `macro_outlook` and that the function gracefully no-ops when the
table is empty.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    # analyst_research stub for migration 0120a (irrelevant to these tests
    # but needed for migrations to apply cleanly).
    with e.connect() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research (id INTEGER PRIMARY KEY, symbol TEXT)"
        ))
        conn.commit()
    run_migrations(engine=e)
    return e


def _seed_macro(eng, *, indicator: str, horizon: str, value: float, source: str,
                low: float | None = None, high: float | None = None,
                as_of_date: str = "2026-04-15"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value,
               central_tendency_low, central_tendency_high, source)
            VALUES (:a, :i, :h, :v, :l, :hi, :s)
        """), {"a": as_of_date, "i": indicator, "h": horizon, "v": value,
               "l": low, "hi": high, "s": source})
        conn.commit()


# ---------------------------------------------------------------------------


def test_bull_uses_sep_central_tendency_high(eng):
    _seed_macro(eng, indicator="real_gdp_yoy", horizon="fy1", value=2.0,
                source="fomc_sep", low=1.8, high=2.4)
    _seed_macro(eng, indicator="fed_funds", horizon="fy1", value=3.9,
                source="fomc_sep", low=3.6, high=4.1)

    from app.engines.analyst_tools import _load_macro_scenarios
    with eng.connect() as conn:
        out = _load_macro_scenarios(conn)
    assert out["bull"]["real_gdp_yoy"] == pytest.approx(2.4)
    assert out["bull"]["regime"] == "expansion_high"
    assert out["bull"]["source_as_of"] == "2026-04-15"


def test_bear_uses_recession_template_when_yc_high(eng):
    _seed_macro(eng, indicator="real_gdp_yoy", horizon="fy1", value=2.0,
                source="fomc_sep", low=1.5, high=2.5)
    _seed_macro(eng, indicator="recession_prob_12m", horizon="fy1",
                value=0.65, source="derived_yc")

    from app.engines.analyst_tools import _load_macro_scenarios
    with eng.connect() as conn:
        out = _load_macro_scenarios(conn)
    # Above 0.5 → recession template, real_gdp_yoy = -0.005 (decimal).
    assert out["bear"]["regime"] == "recession"
    assert out["bear"]["real_gdp_yoy"] == pytest.approx(-0.005)
    assert out["recession_prob_12m"] == pytest.approx(0.65)


def test_bear_uses_central_low_when_yc_low(eng):
    _seed_macro(eng, indicator="real_gdp_yoy", horizon="fy1", value=2.0,
                source="fomc_sep", low=1.5, high=2.5)
    _seed_macro(eng, indicator="recession_prob_12m", horizon="fy1",
                value=0.20, source="derived_yc")

    from app.engines.analyst_tools import _load_macro_scenarios
    with eng.connect() as conn:
        out = _load_macro_scenarios(conn)
    assert out["bear"]["regime"] == "expansion_low"
    assert out["bear"]["real_gdp_yoy"] == pytest.approx(1.5)


def test_no_macro_returns_empty(eng):
    """Empty macro_outlook → empty dict, never crashes."""
    from app.engines.analyst_tools import _load_macro_scenarios
    with eng.connect() as conn:
        out = _load_macro_scenarios(conn)
    assert out == {}


def test_falls_back_to_fred_when_sep_absent(eng):
    """When SEP rows missing, base derives from FRED YoY values."""
    _seed_macro(eng, indicator="real_gdp_yoy", horizon="spot", value=2.3,
                source="fred")
    _seed_macro(eng, indicator="fed_funds", horizon="spot", value=4.5,
                source="fred")

    from app.engines.analyst_tools import _load_macro_scenarios
    with eng.connect() as conn:
        out = _load_macro_scenarios(conn)
    # Without SEP central_tendency_high, bull falls back to base value.
    assert out["base"]["real_gdp_yoy"] == pytest.approx(2.3)
    assert out["bull"]["real_gdp_yoy"] == pytest.approx(2.3)
    assert out["base"]["fed_funds"] == pytest.approx(4.5)


def test_handles_null_conn():
    """Defensive: None conn returns empty dict."""
    from app.engines.analyst_tools import _load_macro_scenarios
    assert _load_macro_scenarios(None) == {}
