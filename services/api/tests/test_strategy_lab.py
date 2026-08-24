"""Tests for the strategy lab.

The lab's whole claim is that it measures a mix over the window its own
holdings actually cover, and says so. Most of what these protect is that
promise: that the window is the intersection, that a short series
truncates everything, and that too little history produces a blank rather
than a confident number.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.compliance.perimeter import assert_no_recommendation
from app.engines.lab import backtest, ingest, stress
from app.migrations.runner import run_migrations


def _seed(conn, asset_id: str, family: str, months: list[str], ret: float, **kw):
    conn.execute(
        text(
            "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
            "observations, is_cash, caveat) VALUES (:a, :l, :f, :fm, :lm, :n, :cash, :cv)"
        ),
        {
            "a": asset_id, "l": kw.get("label", asset_id.title()), "f": family,
            "fm": months[0], "lm": months[-1], "n": len(months),
            "cash": 1 if kw.get("is_cash") else 0, "cv": kw.get("caveat"),
        },
    )
    for m in months:
        conn.execute(
            text(
                "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                "VALUES (:a, :m, :r)"
            ),
            {"a": asset_id, "m": m, "r": ret},
        )


def _months(start_year: int, count: int) -> list[str]:
    out = []
    y, m = start_year, 1
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'lab.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _seed(conn, "long_equity", "Equity", _months(2016, 120), 0.01)
        _seed(conn, "long_bonds", "Bonds", _months(2016, 120), 0.002)
        _seed(conn, "cash", "Cash", _months(2016, 120), 0.001, is_cash=True)
        # The short one: a year and a bit, like the real managed futures series.
        _seed(conn, "short_alt", "Alternatives", _months(2025, 14), 0.02,
              caveat="Barely over a year of history.")
        conn.commit()
    monkeypatch.setattr(backtest, "get_engine", lambda: eng)
    return eng


# --- The window ---------------------------------------------------------------

def test_the_window_is_the_intersection_of_the_holdings(db_engine):
    result = backtest.run_backtest({"long_equity": 0.5, "long_bonds": 0.5})
    assert result["window"]["months"] == 120
    assert result["window"]["first_month"] == "2016-01"


def test_one_short_series_truncates_the_whole_mix(db_engine):
    """The failure every backtest tool makes, made loud instead."""
    result = backtest.run_backtest({"long_equity": 0.9, "short_alt": 0.1})
    # The long series runs to 2025-12 and the short one starts 2025-01, so the
    # overlap is a year — a decade of equity history reduced to twelve months
    # by one holding.
    assert result["window"]["months"] == 12
    assert result["window"]["limited_by"] == "short_alt"
    assert any("shortest history" in n for n in result["notes"])


def test_too_little_history_leaves_the_annual_figures_blank(db_engine, tmp_path):
    """Compounding a part-year move to a yearly rate is arithmetic, not evidence."""
    eng = create_engine(f"sqlite:///{tmp_path / 'tiny.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _seed(conn, "brand_new", "Alternatives", _months(2026, 8), 0.03)
        _seed(conn, "cash", "Cash", _months(2026, 8), 0.001, is_cash=True)
        conn.commit()
    original = backtest.get_engine
    backtest.get_engine = lambda: eng
    try:
        result = backtest.run_backtest({"brand_new": 1.0})
    finally:
        backtest.get_engine = original

    assert result["ok"] is True
    assert result["window"]["confidence"] == "too_short"
    assert result["annualised_return"] is None
    assert result["volatility"] is None
    assert result["sharpe"] is None
    # The realised growth is still a fact and is still reported.
    assert result["total_growth"] > 0


def test_a_thin_window_reports_but_flags(db_engine):
    result = backtest.run_backtest({"short_alt": 1.0})
    assert result["window"]["confidence"] == "thin"
    assert result["annualised_return"] is not None
    assert any("standard error wider than the number" in n for n in result["notes"])


def test_a_long_window_is_reportable(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0})
    assert result["window"]["confidence"] == "reportable"


def test_holdings_with_no_shared_months_are_refused(db_engine, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'disjoint.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _seed(conn, "old_thing", "Equity", _months(2000, 24), 0.01)
        _seed(conn, "new_thing", "Equity", _months(2025, 12), 0.01)
        _seed(conn, "cash", "Cash", _months(2000, 400), 0.001, is_cash=True)
        conn.commit()
    original = backtest.get_engine
    backtest.get_engine = lambda: eng
    try:
        result = backtest.run_backtest({"old_thing": 0.5, "new_thing": 0.5})
    finally:
        backtest.get_engine = original
    assert result["ok"] is False
    assert result["error"] == "no_overlapping_months"


# --- The measurements ---------------------------------------------------------

def test_a_constant_return_compounds_to_the_right_annual_rate(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0})
    assert result["annualised_return"] == pytest.approx(1.01 ** 12 - 1, abs=1e-6)
    assert result["volatility"] == pytest.approx(0.0, abs=1e-9)


def test_sharpe_is_measured_against_the_cash_series(db_engine):
    """A mix that exactly matches cash has no excess and therefore no ratio."""
    assert backtest.run_backtest({"cash": 1.0})["sharpe"] is None
    # A mix above cash with zero excess volatility is undefined, not infinite.
    assert backtest.run_backtest({"long_equity": 1.0})["sharpe"] is None


def test_drawdown_finds_the_trough_and_the_recovery(db_engine, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'dd.db'}")
    run_migrations(engine=eng)
    months = _months(2020, 6)
    path = [0.10, -0.50, 0.20, 0.20, 0.60, 0.05]
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO lab_asset (asset_id, label, family, first_month, last_month, "
            "observations, is_cash) VALUES ('dd','DD','Equity',:fm,:lm,6,0)"
        ), {"fm": months[0], "lm": months[-1]})
        for m, r in zip(months, path):
            conn.execute(text(
                "INSERT INTO lab_asset_return_monthly (asset_id, month, total_return) "
                "VALUES ('dd', :m, :r)"
            ), {"m": m, "r": r})
        _seed(conn, "cash", "Cash", months, 0.0, is_cash=True)
        conn.commit()
    original = backtest.get_engine
    backtest.get_engine = lambda: eng
    try:
        result = backtest.run_backtest({"dd": 1.0})
    finally:
        backtest.get_engine = original

    dd = result["drawdown"]
    assert dd["max_drawdown"] == pytest.approx(-0.50)
    assert dd["trough_month"] == "2020-02"
    assert dd["recovered"] is True
    assert dd["months_to_recover"] == 4


@pytest.mark.parametrize(
    "weights,expected",
    [
        ({}, "no_weights"),
        ({"long_equity": 0.5}, "weights_do_not_sum_to_one"),
        ({"long_equity": 1.2, "cash": -0.2}, "negative_weight"),
        ({"tulips": 1.0}, "unknown_asset"),
    ],
)
def test_weights_are_validated_not_normalised(db_engine, weights, expected):
    assert backtest.run_backtest(weights)["error"] == expected


def test_an_assets_caveat_travels_into_the_result(db_engine):
    result = backtest.run_backtest({"long_equity": 0.9, "short_alt": 0.1})
    assert any("Barely over a year" in n for n in result["notes"])


# --- Ingestion ----------------------------------------------------------------

def test_a_partial_first_month_is_dropped_not_annualised():
    from datetime import date

    daily = [(date(2020, 1, 28), 100.0), (date(2020, 1, 29), 101.0)]
    daily += [(date(2020, 2, d), 102.0) for d in range(1, 20)]
    monthly, _ = ingest.to_monthly(daily)
    # January had two observations; it cannot be a month.
    assert [m["month"] for m in monthly] == []


def test_a_gap_between_months_breaks_the_chain():
    from datetime import date

    daily = [(date(2020, 1, d), 100.0) for d in range(1, 25)]
    daily += [(date(2020, 6, d), 200.0) for d in range(1, 25)]
    daily += [(date(2020, 7, d), 210.0) for d in range(1, 25)]
    monthly, flags = ingest.to_monthly(daily)
    assert [m["month"] for m in monthly] == ["2020-07"]
    assert any("gap before 2020-06" in f for f in flags)


def test_a_month_whose_price_never_moves_is_flagged():
    from datetime import date

    daily = [(date(2020, 1, d), 100.0) for d in range(1, 25)]
    daily += [(date(2020, 2, d), 100.0) for d in range(1, 25)]
    _, flags = ingest.to_monthly(daily)
    assert any("stale month 2020-02" in f for f in flags)


# --- Stress -------------------------------------------------------------------

def test_stress_compounds_across_a_named_window():
    path = [{"month": m, "return": 0.0} for m in _months(2019, 36)]
    for row in path:
        if row["month"] in ("2020-02", "2020-03"):
            row["return"] = -0.20
    result = stress.run_stress(path)
    covid = next(e for e in result["episodes"] if e["key"] == "covid_crash")
    assert covid["covered"] is True
    assert covid["return"] == pytest.approx(0.8 * 0.8 - 1.0)


def test_an_episode_outside_the_window_is_marked_uncovered():
    path = [{"month": m, "return": 0.01} for m in _months(2025, 14)]
    result = stress.run_stress(path)
    covid = next(e for e in result["episodes"] if e["key"] == "covid_crash")
    assert covid["covered"] is False
    assert covid["return"] is None


def test_a_partially_covered_episode_says_so():
    path = [{"month": m, "return": 0.0} for m in ("2020-03", "2020-04", "2020-05")]
    result = stress.run_stress(path)
    covid = next(e for e in result["episodes"] if e["key"] == "covid_crash")
    assert covid["covered"] is False
    assert "1 of 2 months" in covid["partial_note"]


def test_what_a_decade_cannot_contain_is_named():
    path = [{"month": m, "return": 0.0} for m in _months(2016, 120)]
    result = stress.run_stress(path)
    assert "lost decade" in result["absent_from_window"]


# --- Perimeter ----------------------------------------------------------------

def test_lab_output_passes_the_advice_perimeter(db_engine):
    result = backtest.run_backtest({"long_equity": 0.6, "long_bonds": 0.4})
    assert_no_recommendation(result)
    assert_no_recommendation(stress.run_stress(result["monthly_path"]))


def test_nothing_in_a_backtest_scores_the_mix(db_engine):
    """No cross-mix judgement anywhere in the result.

    `best_month` stays: it is a fact about this mix's own history, in the same
    way `worst_month` is. What must never appear is a field that orders one mix
    against another.
    """
    result = backtest.run_backtest({"long_equity": 0.6, "long_bonds": 0.4})
    forbidden = {"score", "rank", "recommended", "grade", "rating", "verdict"}
    assert not any(f in key.lower() for key in result for f in forbidden)
    assert set(result["best_month"]) == {"month", "return"}


# --- Custom windows -----------------------------------------------------------

def test_a_window_narrows_and_never_widens(db_engine):
    """A requested range outside the data cannot conjure history."""
    result = backtest.run_backtest(
        {"long_equity": 1.0}, first_month="1990-01", last_month="2099-12"
    )
    assert result["window"]["first_month"] == "2016-01"
    assert result["window"]["is_narrowed"] is False


def test_a_narrowed_window_is_marked_as_narrowed(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0}, first_month="2020-01")
    assert result["window"]["is_narrowed"] is True
    assert result["window"]["first_month"] == "2020-01"
    assert result["window"]["available_first_month"] == "2016-01"


def test_a_trailing_window_takes_the_most_recent_months(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0}, trailing_months=24)
    assert result["window"]["months"] == 24
    assert result["window"]["last_month"] == "2025-12"


def test_the_window_says_which_named_stretches_it_leaves_out(db_engine):
    """Choosing a range that misses the bad years is how a backtest lies.

    Naming the omissions is the counterweight to letting anyone pick a range,
    and it is the reason the control is safe to offer at all.
    """
    result = backtest.run_backtest({"long_equity": 1.0}, first_month="2023-01")
    assert "Covid crash" in result["window"]["excludes"]
    assert "the 2022 inflation shock" in result["window"]["excludes"]
    assert any("leaves out" in n for n in result["notes"])


def test_a_full_window_excludes_nothing(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0})
    assert result["window"]["excludes"] == []
    assert not any("leaves out" in n for n in result["notes"])


def test_a_window_that_empties_the_series_is_refused(db_engine):
    result = backtest.run_backtest({"long_equity": 1.0}, first_month="2099-01")
    assert result["ok"] is False
    assert result["error"] == "no_overlapping_months"
