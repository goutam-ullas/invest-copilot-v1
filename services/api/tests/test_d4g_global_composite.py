from __future__ import annotations

import copy

import pytest

from app.fund_policy import d4_v6_deep_history as d4
from app.fund_policy import d4g_global_composite as global_panel


ISOS = ("USA", "NLD", "AUS", "BEL", "CHE", "DNK", "FRA", "GBR", "SWE")


def _rows(*, missing: bool = True):
    rows = []
    for iso in ISOS:
        for year in range(1999, 2021):
            rows.append({
                "iso": iso,
                "country": iso,
                "year": year,
                "xrusd": 1.0 if iso == "USA" else 2.0,
                "cpi": 100 * (1.02 ** (year - 1999)),
                "eq_tr": None if missing and iso == "BEL" and year == 2004 else 0.08,
                "bond_tr": 0.03,
                "bill_rate": 0.01,
            })
    return rows


@pytest.fixture(scope="module")
def result():
    return global_panel.construct(
        _rows(),
        d4.POINTS,
        availability_span=(2000, 2020),
        clean_span=(2005, 2020),
        bootstrap_replicates=100,
    )


def test_three_panels_remain_separate(result):
    assert set(result["panels"]) == {"AVAILABILITY_CONDITIONED", "LAGGED_ADVERSE", "CLEAN_LAGGED"}
    assert result["panels"]["AVAILABILITY_CONDITIONED"]["first_year"] == 2000
    assert result["panels"]["CLEAN_LAGGED"]["first_year"] == 2005
    assert result["panels"]["LAGGED_ADVERSE"]["adverse_assignment_count"] == 1


def test_adverse_missing_asset_is_not_renormalized(result):
    assignments = result["content_sanity"]["adverse_assignments"]
    assert assignments == [{"year": 2004, "iso": "BEL", "field": "eq_tr"}]
    assert result["panels"]["LAGGED_ADVERSE"]["points"]["R16"]["annualized_real_return"] < result["panels"]["AVAILABILITY_CONDITIONED"]["points"]["R16"]["annualized_real_return"]


def test_hurdles_bootstrap_and_regret_are_complete(result):
    for panel in result["panels"].values():
        for horizon in ("7", "10"):
            assert panel["windows"][horizon]["overlapping_window_count"] > 0
            for point in d4.POINTS:
                for metric in global_panel.METRICS:
                    row = panel["windows"][horizon]["points"][point][metric]
                    assert 0 <= row["rate"] <= 1
                    assert row["bootstrap"]["replicates"] == 100
        assert len(panel["adjacent_regret_10y"]) == 6
        first_regret = panel["adjacent_regret_10y"]["R04__R06"]
        assert first_regret["median_wealth_difference_per_100"] > 0
        assert first_regret["break_even_annualized_premium"]["maximum"] < 0


def test_weighting_sensitivities_are_present(result):
    for panel in ("AVAILABILITY_CONDITIONED", "CLEAN_LAGGED"):
        sensitivity = result["weighting_sensitivities"][panel]
        assert sensitivity["common_country_set"]
        assert "usa_50pct" in sensitivity
        assert set(sensitivity["leave_one_out"]) == set(ISOS)
        assert sensitivity["usa_50pct"]["maximum_country_weight"]["maximum"] == 0.5
        assert "NLD_BILL_PLUS_2_5_CLEARANCE" in sensitivity["usa_50pct"]["windows"]["7"]["points"]["R04"]
        assert len(sensitivity["common_country_balanced"]["adjacent_regret_10y"]) == 6


def test_cross_currency_formula():
    rows = _rows(missing=False)
    current = next(row for row in rows if row["iso"] == "AUS" and row["year"] == 2001)
    current["xrusd"] = 4.0
    lookup, _, _ = global_panel._load(rows)
    converted = global_panel._converted_assets(lookup, "AUS", 2001)
    assert converted["eq_tr"] == pytest.approx(-0.46)


def test_hurdle_and_common_bootstrap_formulas(result):
    availability = result["panels"]["AVAILABILITY_CONDITIONED"]
    assert availability["windows"]["7"]["points"]["R04"]["INFLATION_PLUS_3_CLEARANCE"]["rate"] == 0
    assert availability["windows"]["7"]["points"]["R16"]["INFLATION_PLUS_3_CLEARANCE"]["rate"] == 1
    identical = {point: [True, False] * 10 for point in d4.POINTS}
    intervals = global_panel._bootstrap(identical, "TEST", 7, "TEST", 100)
    assert len({tuple(value["interval"]) for value in intervals.values()}) == 1


def test_completed_and_censored_recovery_are_distinct():
    assert global_panel._drawdown_and_recovery([-0.1, 0.2]) == pytest.approx((-0.1, 1, 1))
    assert global_panel._drawdown_and_recovery([-0.1, 0.0]) == pytest.approx((-0.1, 0, 2))


def test_whole_country_fx_disappearance_assigns_all_assets():
    rows = _rows(missing=False)
    next(row for row in rows if row["iso"] == "BEL" and row["year"] == 2004)["xrusd"] = None
    result = global_panel.construct(rows, d4.POINTS, availability_span=(2000, 2020), clean_span=(2005, 2020), bootstrap_replicates=10)
    assignments = [row for row in result["content_sanity"]["adverse_assignments"] if row["iso"] == "BEL" and row["year"] == 2004]
    assert {row["field"] for row in assignments} == {"eq_tr", "bond_tr", "bill_rate"}


def test_clean_loo_uses_actual_lagged_membership():
    rows = _rows()
    for year in range(1999, 2021):
        rows.append({
            "iso": "NEW", "country": "NEW", "year": year, "xrusd": 2.0, "cpi": 100.0,
            "eq_tr": 0.05 if year == 2020 else None, "bond_tr": 0.02 if year == 2020 else None,
            "bill_rate": 0.01 if year == 2020 else None,
        })
    result = global_panel.construct(rows, d4.POINTS, availability_span=(2000, 2020), clean_span=(2005, 2020), bootstrap_replicates=10)
    assert "NEW" in result["weighting_sensitivities"]["AVAILABILITY_CONDITIONED"]["leave_one_out"]
    assert "NEW" not in result["weighting_sensitivities"]["CLEAN_LAGGED"]["leave_one_out"]


def test_deterministic_and_no_authority(result):
    repeated = global_panel.construct(
        copy.deepcopy(_rows()),
        d4.POINTS,
        availability_span=(2000, 2020),
        clean_span=(2005, 2020),
        bootstrap_replicates=100,
    )
    assert repeated == result
    assert set(result["authority"].values()) == {False}
    assert set(result["content_sanity"]["converted_by_asset"]) == {"eq_tr", "bond_tr", "bill_rate"}
    assert result["content_sanity"]["nld_inflation"]["summary"]["count"] == 21
    assert "longest_completed_real_underwater_years" in result["panels"]["CLEAN_LAGGED"]["points"]["R04"]


def test_invalid_proxy_and_clean_gap_fail_closed():
    wrong = dict(d4.POINTS)
    wrong["R04"] = (1.0, 0.0, 0.0)
    with pytest.raises(global_panel.D4GGlobalCompositeError, match="proxy weights"):
        global_panel.construct(_rows(), wrong, availability_span=(2000, 2020), clean_span=(2005, 2020), bootstrap_replicates=10)
    rows = _rows()
    next(row for row in rows if row["iso"] == "AUS" and row["year"] == 2010)["xrusd"] = None
    with pytest.raises(global_panel.D4GGlobalCompositeError, match="unobservable"):
        global_panel.construct(rows, d4.POINTS, availability_span=(2000, 2020), clean_span=(2005, 2020), bootstrap_replicates=10)
