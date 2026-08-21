from datetime import date

import pytest

from scripts.run_f12_current_equity_translation_bridge_v1 import (
    exact_date_overlap_returns,
    latest_common_monthly_levels,
    monthly_index_returns,
    monthly_proxy_returns,
    numeric_summary,
)


def market_rows(months=("2006-07", "2006-08")):
    rows = []
    for month_index, month in enumerate(months):
        observed = f"{month}-28"
        for symbol, base in (("SPY", 100), ("EFA", 80), ("EEM", 60)):
            rows.append({"symbol": symbol, "observed_date": observed, "close_tr": base * (1.1**month_index), "source": "yfinance"})
    return rows


def test_monthly_proxy_uses_eur_levels_and_frozen_weights(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    fx = [{"date": "2006-07-28", "value": 1.0}, {"date": "2006-08-28", "value": 1.0}]
    levels, _, dates = latest_common_monthly_levels(market_rows(), fx)
    returns = monthly_proxy_returns(levels)
    assert dates["2006-08"] == date(2006, 8, 28).isoformat()
    assert returns["2006-08"] == pytest.approx(0.10)


def test_missing_required_month_fails_closed(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    with pytest.raises(ValueError, match="overlap is incomplete"):
        latest_common_monthly_levels(market_rows(("2006-07",)), [{"date": "2006-07-28", "value": 1.0}])


def test_hicp_requires_exact_month_universe(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    levels, returns = monthly_index_returns([{"observation_date": "2006-07-01", "value": 100}, {"observation_date": "2006-08-01", "value": 102}])
    assert levels["2006-07"] == 100
    assert returns["2006-08"] == pytest.approx(0.02)


def test_duplicate_market_date_fails_closed(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    rows = market_rows()
    rows.append(dict(rows[0]))
    fx = [{"date": "2006-07-28", "value": 1.0}, {"date": "2006-08-28", "value": 1.0}]
    with pytest.raises(ValueError, match="uniqueness"):
        latest_common_monthly_levels(rows, fx)


def test_aggregated_conflicting_values_fail_closed(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    rows = market_rows()
    rows[0]["distinct_value_count"] = 2
    fx = [{"date": "2006-07-28", "value": 1.0}, {"date": "2006-08-28", "value": 1.0}]
    with pytest.raises(ValueError, match="uniqueness"):
        latest_common_monthly_levels(rows, fx)


def test_numeric_summary_makes_source_sanity_explicit():
    assert numeric_summary([1.0, 2.0, 3.0]) == {
        "minimum": 1.0,
        "maximum": 3.0,
        "sign_counts": {"negative": 0, "zero": 0, "positive": 3},
        "missing_count": 0,
    }


def test_fx_conversion_changes_proxy_return(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2006-07", "2006-08"])
    fx = [{"date": "2006-07-28", "value": 1.0}, {"date": "2006-08-28", "value": 1.1}]
    levels, _, _ = latest_common_monthly_levels(market_rows(), fx)
    assert monthly_proxy_returns(levels)["2006-08"] == pytest.approx(0.0)


def test_exact_date_overlap_rejects_duplicate_nav(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2011-06", "2011-07"])
    rows = []
    for idx, month in enumerate(("2011-06", "2011-07")):
        for symbol, base in (("SPY", 100), ("EFA", 80), ("EEM", 60)):
            rows.append({"symbol": symbol, "observed_date": f"{month}-28", "close_tr": base * (1.1**idx), "distinct_value_count": 1})
    nav = [{"date": "2011-06-28", "value": 100}, {"date": "2011-06-28", "value": 101}, {"date": "2011-07-28", "value": 110}]
    fx = [{"date": "2011-06-28", "value": 1}, {"date": "2011-07-28", "value": 1}]
    with pytest.raises(ValueError, match="NAV rows violate uniqueness"):
        exact_date_overlap_returns(rows, nav, fx)


def test_exact_date_overlap_uses_identical_endpoints(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2011-06", "2011-07"])
    rows = []
    for idx, month in enumerate(("2011-06", "2011-07")):
        for symbol, base in (("SPY", 100), ("EFA", 80), ("EEM", 60)):
            rows.append({"symbol": symbol, "observed_date": f"{month}-28", "close_tr": base * (1.1**idx), "distinct_value_count": 1})
    nav = [{"date": "2011-06-27", "value": 999}, {"date": "2011-06-28", "value": 100}, {"date": "2011-07-28", "value": 110}]
    fx = [{"date": "2011-06-28", "value": 1}, {"date": "2011-07-28", "value": 1}]
    proxy, exact, _, dates = exact_date_overlap_returns(rows, nav, fx)
    assert proxy == pytest.approx([0.10])
    assert exact == pytest.approx([0.10])
    assert dates == {"2011-06": "2011-06-28", "2011-07": "2011-07-28"}


def test_exact_date_overlap_rejects_nonpositive_nav(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2011-06", "2011-07"])
    rows = []
    for idx, month in enumerate(("2011-06", "2011-07")):
        for symbol, base in (("SPY", 100), ("EFA", 80), ("EEM", 60)):
            rows.append({"symbol": symbol, "observed_date": f"{month}-28", "close_tr": base * (1.1**idx), "distinct_value_count": 1})
    nav = [{"date": "2011-06-28", "value": 0}, {"date": "2011-07-28", "value": 110}]
    fx = [{"date": "2011-06-28", "value": 1}, {"date": "2011-07-28", "value": 1}]
    with pytest.raises(ValueError, match="positivity"):
        exact_date_overlap_returns(rows, nav, fx)


def test_exact_date_overlap_rejects_missing_month(monkeypatch):
    monkeypatch.setattr("scripts.run_f12_current_equity_translation_bridge_v1.month_range", lambda _a, _b: ["2011-06", "2011-07"])
    rows = []
    for symbol, base in (("SPY", 100), ("EFA", 80), ("EEM", 60)):
        rows.append({"symbol": symbol, "observed_date": "2011-06-28", "close_tr": base, "distinct_value_count": 1})
    nav = [{"date": "2011-06-28", "value": 100}]
    fx = [{"date": "2011-06-28", "value": 1}]
    with pytest.raises(ValueError, match="not continuous"):
        exact_date_overlap_returns(rows, nav, fx)
