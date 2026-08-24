"""Tests for the dispersion bootstrap and the conditional analogue.

Both are forward-looking surfaces, so both are one careless framing away
from becoming forecasts. These protect the framing as much as the maths.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.lab import analogue, backtest as lab_backtest, dispersion
from app.migrations.runner import run_migrations


def _months(start_year: int, count: int) -> list[str]:
    out, y, m = [], start_year, 1
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'fwd.db'}")
    run_migrations(engine=eng)
    months = _months(2010, 180)
    # A deliberately lumpy series so demeaning and blocking have something to do.
    pattern = [0.03, -0.02, 0.01, 0.04, -0.05, 0.02]
    with eng.connect() as conn:
        for asset, family, base in (
            ("global_equity", "Equity", 0.0),
            ("nominal_bonds", "Bonds", -0.02),
            ("cash", "Cash", -0.028),
        ):
            conn.execute(text(
                "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
                "observations, is_cash) VALUES (:a, :l, :f, :fm, :lm, :n, :c)"
            ), {
                "a": asset, "l": asset.title(), "f": family,
                "fm": months[0], "lm": months[-1], "n": len(months),
                "c": 1 if asset == "cash" else 0,
            })
            for i, m in enumerate(months):
                conn.execute(text(
                    "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                    "VALUES (:a, :m, :r)"
                ), {"a": asset, "m": m, "r": pattern[i % len(pattern)] + base})
        conn.commit()
    for module in (lab_backtest, dispersion):
        monkeypatch.setattr(module, "get_engine", lambda: eng)
    return eng


# --- Dispersion ---------------------------------------------------------------

def test_the_distribution_centres_on_the_assumed_return_not_the_historical_one(db_engine):
    """The line that makes this dispersion rather than a forecast.

    The historical mean is subtracted before resampling, so moving the
    assumption moves the whole distribution with it. If the level were left
    in, this would be quietly claiming the next decade resembles the last.
    """
    low = dispersion.run_dispersion({"global_equity": 1.0}, 0.03, horizon_years=10, paths=400)
    high = dispersion.run_dispersion({"global_equity": 1.0}, 0.08, horizon_years=10, paths=400)
    assert low["annualised"]["p50"] == pytest.approx(0.03, abs=0.02)
    assert high["annualised"]["p50"] == pytest.approx(0.08, abs=0.02)
    assert high["annualised"]["p50"] > low["annualised"]["p50"] + 0.03


def test_the_spread_comes_from_the_data_not_the_assumption(db_engine):
    """Changing the level shifts the distribution without reshaping it."""
    low = dispersion.run_dispersion({"global_equity": 1.0}, 0.03, horizon_years=10, paths=400)
    high = dispersion.run_dispersion({"global_equity": 1.0}, 0.08, horizon_years=10, paths=400)
    low_spread = low["annualised"]["p95"] - low["annualised"]["p05"]
    high_spread = high["annualised"]["p95"] - high["annualised"]["p05"]
    assert low_spread == pytest.approx(high_spread, abs=0.02)


def test_it_is_reproducible(db_engine):
    a = dispersion.run_dispersion({"global_equity": 1.0}, 0.05, horizon_years=5, paths=300)
    b = dispersion.run_dispersion({"global_equity": 1.0}, 0.05, horizon_years=5, paths=300)
    assert a["annualised"] == b["annualised"]


def test_the_method_matches_the_research(db_engine):
    """Parameters are taken from the fund research, not chosen fresh here."""
    result = dispersion.run_dispersion({"global_equity": 1.0}, 0.05, paths=300)
    method = result["method"]
    assert method["block_length_months"] == 12
    assert method["shared_cross_sleeve_blocks"] is True
    assert method["historical_return_level_removed"] is True
    assert method["structural_cases_have_probabilities"] is False


def test_too_short_a_record_is_refused_rather_than_resampled(db_engine, tmp_path):
    """A bootstrap over two blocks is two answers with noise on top."""
    eng = create_engine(f"sqlite:///{tmp_path / 'tiny.db'}")
    run_migrations(engine=eng)
    months = _months(2024, 24)
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
            "observations, is_cash) VALUES ('short','Short','Equity',:fm,:lm,24,0)"
        ), {"fm": months[0], "lm": months[-1]})
        for m in months:
            conn.execute(text(
                "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                "VALUES ('short', :m, 0.01)"
            ), {"m": m})
        conn.commit()
    original = dispersion.get_engine
    dispersion.get_engine = lambda: eng
    lab_backtest_original = lab_backtest.get_engine
    lab_backtest.get_engine = lambda: eng
    try:
        result = dispersion.run_dispersion({"short": 1.0}, 0.05)
    finally:
        dispersion.get_engine = original
        lab_backtest.get_engine = lab_backtest_original
    assert result["ok"] is False
    assert result["error"] == "history_too_short_to_bootstrap"


def test_dispersion_states_what_it_cannot_draw(db_engine):
    """It can only resample regimes the record contains."""
    result = dispersion.run_dispersion({"global_equity": 1.0}, 0.05, paths=300)
    assert result["is_forecast"] is False
    assert "lost decade" in result["cannot_draw"]
    assert any("not a forecast" in r for r in result["refusals"])


def test_no_probability_language_in_the_dispersion_keys(db_engine):
    result = dispersion.run_dispersion({"global_equity": 1.0}, 0.05, paths=300)
    keys = " ".join(result.keys()).lower()
    for word in ("probability", "likelihood", "chance", "confidence"):
        assert word not in keys


# --- Conditional analogue -----------------------------------------------------

@pytest.fixture
def century_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'cent.db'}")
    run_migrations(engine=eng)
    import app.engines.century.returns as century_returns
    with eng.connect() as conn:
        for year in range(1900, 2001):
            # One inflationary decade, so a condition search has exactly one
            # episode to find and many overlapping windows over it.
            inflation = 0.08 if 1970 <= year <= 1979 else 0.02
            for country, cls, value in (
                ("GLB", "equity", 0.06), ("USA", "bond_long", 0.03),
                ("USA", "bill", 0.01), ("USA", "inflation", inflation),
            ):
                conn.execute(text(
                    "INSERT INTO asset_return_annual (country_iso, year, asset_class, "
                    "nominal_return, real_return, source, source_vintage) "
                    "VALUES (:c, :y, :ac, :v, :v, 't', 'v0')"
                ), {"c": country, "y": year, "ac": cls, "v": value})
        conn.commit()
    monkeypatch.setattr(century_returns, "get_engine", lambda: eng)
    return eng


def test_it_finds_the_stretches_that_met_the_condition(century_engine):
    result = analogue.find_analogues(
        {"global_equity": 0.6, "nominal_bonds": 0.4},
        field="inflation", operator=">=", threshold=0.05, window_years=5,
    )
    assert result["ok"] is True
    assert result["match_count"] > 0
    assert all(1966 <= m["first_year"] <= 1979 for m in result["matches"])


def test_overlapping_windows_are_not_counted_as_independent(century_engine):
    """Ten views of one decade is one observation, and the output says so."""
    result = analogue.find_analogues(
        {"global_equity": 0.6, "nominal_bonds": 0.4},
        field="inflation", operator=">=", threshold=0.05, window_years=5,
    )
    assert result["distinct_episodes"] == 1
    assert result["match_count"] > result["distinct_episodes"]
    assert "not independent draws" in result["independence_note"]


def test_a_condition_nothing_meets_returns_nothing_rather_than_the_nearest(century_engine):
    result = analogue.find_analogues(
        {"global_equity": 1.0},
        field="inflation", operator=">=", threshold=0.50, window_years=5,
    )
    assert result["ok"] is True
    assert result["match_count"] == 0
    assert result["summary"] is None
    assert "No stretch" in result["independence_note"]


def test_the_searched_span_is_reported(century_engine):
    """It is bounded by the mix's own legs, which users will not expect."""
    result = analogue.find_analogues({"global_equity": 1.0}, window_years=5)
    assert result["searched"]["first_year"] == 1900
    assert result["searched"]["last_year"] == 2000


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"operator": "~="}, "unknown_operator"),
        ({"window_years": 99}, "window_out_of_range"),
        ({"window_years": 0}, "window_out_of_range"),
    ],
)
def test_analogue_inputs_are_validated(century_engine, kwargs, expected):
    result = analogue.find_analogues({"global_equity": 1.0}, **kwargs)
    assert result["error"] == expected


def test_forward_surfaces_pass_the_advice_perimeter(db_engine, century_engine):
    assert_no_recommendation(
        dispersion.run_dispersion({"global_equity": 1.0}, 0.05, paths=300)
    )
    assert_no_recommendation(analogue.find_analogues({"global_equity": 1.0}, window_years=5))
