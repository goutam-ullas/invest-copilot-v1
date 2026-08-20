import pytest

from app.fund_policy.eqa2_equity_architecture import (
    REGIONS, capped_inverse_volatility, century_equity_series, lagged_inverse_volatility_returns,
    modern_leadership_summary, pairwise_regret,
)


def test_inverse_volatility_cap_is_respected():
    weights = capped_inverse_volatility({"US_LARGE": 0.01, "DEVELOPED_EX_US": 0.10, "EMERGING": 0.20, "US_SMALL": 0.30})
    assert sum(weights.values()) == pytest.approx(1)
    assert max(weights.values()) <= 0.40 + 1e-12
    assert weights["US_LARGE"] == pytest.approx(0.40)


def test_lagged_inverse_volatility_does_not_consume_current_return():
    months = [f"{2000 + index // 12:04d}-{index % 12 + 1:02d}" for index in range(48)]
    components = {
        name: [0.01 + ordinal * 0.001 + ((index % 3) - 1) * (ordinal + 1) * 0.0005 for index in range(48)]
        for ordinal, name in enumerate(REGIONS)
    }
    base = lagged_inverse_volatility_returns(months, components)[1]
    changed = {name: list(values) for name, values in components.items()}
    changed["US_LARGE"][36] = 9.0
    mutated = lagged_inverse_volatility_returns(months, changed)[1]
    assert base[months[36]] == mutated[months[36]]


def test_pairwise_regret_reports_both_directions_through_sign():
    result = pairwise_regret({"A": [0.02] * 30, "B": [0.01] * 30}, horizon=12, periods_per_year=12)
    row = result["A__B"]
    assert row["first_underperformance_rate"] == 0
    assert row["median_wealth_difference_per_100"] > 0
    assert row["effective_nonoverlapping_window_count"] == 2


def test_leadership_uses_complete_calendar_years_only():
    months = [f"2020-{month:02d}" for month in range(1, 13)] + ["2021-01"]
    regional = {name: [0.01] * 13 for name in REGIONS}
    regional["US_LARGE"] = [0.02] * 13
    candidates = {"C": [0.015] * 13}
    result = modern_leadership_summary(months, regional, candidates)
    assert result["US_LEADS"]["years"] == ["2020"]
    assert result["US_TRAILS"]["year_count"] == 0


def test_century_concentration_series_preserves_frozen_weight_ordering():
    rows = []
    for iso in ("USA", "NLD", "AUS", "BEL", "CHE", "DNK", "FRA", "GBR", "SWE"):
        for year in range(1879, 2021):
            equity = (0.20 if year % 2 == 0 else -0.10) if iso == "USA" else 0.05
            rows.append({
                "iso": iso, "country": iso, "year": year, "xrusd": 1.0,
                "cpi": 100 * 1.02 ** (year - 1879), "eq_tr": equity,
                "bond_tr": 0.03, "bill_rate": 0.01,
            })
    years, series, metadata = century_equity_series(rows, "AVAILABILITY_CONDITIONED")
    assert (years[0], years[-1]) == (1880, 2020)
    assert metadata["leadership"]["USA_LEADS"]["year_count"] > 0
    assert metadata["leadership"]["USA_TRAILS"]["year_count"] > 0
    even = years.index(1880)
    assert series["USA_ONLY"][even] > series["GLOBAL_US70"][even] > series["GLOBAL_US50"][even] > series["GLOBAL_EX_US"][even]
