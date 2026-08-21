from pathlib import Path

import pytest

from app.fund_policy.v15_era_outcome_panel_v2 import (
    carry_forward_quarterly, duration_returns, equity_eur_returns,
    linker_model_returns, monthly_last,
)


def test_monthly_last_and_duration_return_are_deterministic():
    rows = [
        {"date": "2002-01-01", "value": "100"},
        {"date": "2002-01-31", "value": "101"},
        {"date": "2002-02-28", "value": "102"},
    ]
    assert monthly_last(rows, "date", "value") == {"2002-01": 101.0, "2002-02": 102.0}
    result = duration_returns({"2002-01": 5.0, "2002-02": 4.9})
    assert result["2002-02"] == pytest.approx(0.05 / 12 + 7 * 0.001)


def test_equity_does_not_use_emerging_market_before_availability():
    market = []
    for symbol, first, second in (("SPY", 100, 110), ("EFA", 200, 220)):
        market += [
            {"symbol": symbol, "date": "2002-01-31", "close_tr": str(first)},
            {"symbol": symbol, "date": "2002-02-28", "close_tr": str(second)},
        ]
    market.append({"symbol": "EEM", "date": "2003-05-30", "close_tr": "100"})
    fx = [{"date": "2002-01-31", "value": "1"}, {"date": "2002-02-28", "value": "1"}]
    assert equity_eur_returns(market, fx)["2002-02"] == pytest.approx(0.10)


def test_equity_combines_returns_not_arbitrary_index_levels():
    market = []
    for symbol, first, second in (("SPY", 10, 11), ("EFA", 1000, 1000), ("EEM", 100, 100)):
        market += [
            {"symbol": symbol, "date": "2003-05-30", "close_tr": str(first)},
            {"symbol": symbol, "date": "2003-06-30", "close_tr": str(second)},
        ]
    fx = [{"date": "2003-05-30", "value": "1"}, {"date": "2003-06-30", "value": "1"}]
    assert equity_eur_returns(market, fx)["2003-06"] == pytest.approx(0.055)


def test_linker_uses_only_latest_available_expectation():
    expected = carry_forward_quarterly({"2001-11": 2.0, "2002-02": 2.1}, ("2002-01", "2002-02"))
    assert expected == {"2002-01": 2.0, "2002-02": 2.1}
    result = linker_model_returns(
        {"2002-01": 5.0, "2002-02": 5.0},
        {"2001-11": 2.0, "2002-02": 2.1},
        {"2002-01": 100.0, "2002-02": 100.2},
    )
    assert "2002-02" in result


def test_repository_spf_archive_produces_pre_2002_expectation():
    from app.fund_policy.v15_era_outcome_panel_v2 import spf_long_term_inflation

    root = Path(__file__).resolve().parents[3]
    archive = root / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v15-program-a-era-sources-v2/ecb-spf.zip"
    values = spf_long_term_inflation(str(archive))
    assert "2001-11" in values
    assert "2025-11" in values
    assert 1.0 <= values["2001-11"] <= 3.0
