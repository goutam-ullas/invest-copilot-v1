from __future__ import annotations

import math
from collections import Counter, defaultdict

import hashlib

import pytest

from app.fund_policy import d4_v6_deep_history as d4


pytestmark = pytest.mark.unit


def _row(equity=0.08, bond=0.03, bill=0.01, inflation=0.02):
    row = {"equity": equity, "bond": bond, "bill_rate_proxy": bill, "inflation": inflation}
    row["equity_real"] = (1 + equity) / (1 + inflation) - 1
    for point, weights in d4.POINTS.items():
        nominal = weights[0] * equity + weights[1] * bond + weights[2] * bill
        row[point] = nominal
        row[f"{point}_real"] = (1 + nominal) / (1 + inflation) - 1
    return row


def test_seven_proxy_mappings_are_fully_invested_and_ordered():
    assert list(d4.POINTS) == ["R04", "R06", "R08", "R10", "R12", "R14", "R16"]
    assert all(sum(weights) == pytest.approx(1) for weights in d4.POINTS.values())
    assert [weights[0] for weights in d4.POINTS.values()] == sorted(weights[0] for weights in d4.POINTS.values())


def test_normalized_bill_rate_is_used_directly_without_division():
    countries = {"AAA": {1999: {"eq_tr": None, "bond_tr": None, "bill_rate": None, "cpi": 100.0}, 2000: {"eq_tr": 0.0, "bond_tr": 0.0, "bill_rate": 0.10, "cpi": 100.0}}}
    row = d4.build_panel(countries)["AAA"][2000]
    assert row["R04"] == pytest.approx(d4.POINTS["R04"][2] * 0.10)


def test_window_measurements_use_compounding_real_drawdown_and_both_horizons():
    panel = {"AAA": {year: _row() for year in range(1990, 2011)}}
    seven = d4.window_records(panel, 7)
    ten = d4.window_records(panel, 10)
    assert len(seven) == 15
    assert len(ten) == 12
    expected = math.prod(1 + panel["AAA"][year]["R08"] for year in range(1990, 1997))
    assert seven[0]["points"]["R08"]["nominal_wealth"] == pytest.approx(expected)
    assert seven[0]["points"]["R08"]["INFLATION_PLUS_3_CLEARANCE"] is False


def test_drawdown_and_underwater_include_terminal_censoring():
    drawdown, duration = d4.drawdown_and_underwater([-0.20, 0.10])
    assert drawdown == pytest.approx(-0.20)
    assert duration == 2
    drawdown, duration = d4.drawdown_and_underwater([-0.20, 0.25])
    assert drawdown == pytest.approx(-0.20)
    assert duration == 1


def test_correlation_state_uses_only_ten_preceding_years():
    rows = {year: _row(equity=(year - 1990) / 100, bond=(year - 1990) / 200) for year in range(1990, 2001)}
    states = d4.correlation_states({"AAA": rows})["AAA"]
    assert states[2000] == "POSITIVE_CORRELATION"
    rows[2000]["equity"] = -0.99
    assert d4.correlation_states({"AAA": rows})["AAA"][2000] == "POSITIVE_CORRELATION"


def _bootstrap_records():
    records = []
    for country_index in range(5):
        for end_year in range(1900, 1935):
            points = {}
            for point_index, point in enumerate(d4.POINTS):
                points[point] = {metric: (end_year + country_index + point_index) % 3 != 0 for metric in d4.METRIC_IDS}
            records.append({"country": f"C{country_index}", "end_year": end_year, "points": points})
    return records


def test_bootstrap_is_deterministic_and_preserves_all_points():
    first = d4.bootstrap_intervals(_bootstrap_records(), 7, d4.METRIC_IDS[0], replicates=100)
    second = d4.bootstrap_intervals(_bootstrap_records(), 7, d4.METRIC_IDS[0], replicates=100)
    assert first == second
    assert list(first) == list(d4.POINTS)
    assert all(value["finite_replicates"] == 100 for value in first.values())


def test_bootstrap_matches_literal_d4_draw_oracle_and_common_draws():
    records = _bootstrap_records()
    result = d4.bootstrap_intervals(records, 7, d4.METRIC_IDS[0], replicates=10_000)
    countries = [f"C{index}" for index in range(5)]
    lookup = defaultdict(dict)
    for row in records:
        lookup[row["country"]][row["end_year"]] = bool(row["points"]["R04"][d4.METRIC_IDS[0]])
    low, high = 1900, 1934
    starts = list(range(low, high - 8))
    seed = int.from_bytes(hashlib.sha256(b"20260815|D4V6|7Y|INFLATION_PLUS_3_CLEARANCE").digest()[:8], "big")
    rng = d4.np.random.Generator(d4.np.random.PCG64(seed))
    values = []
    for _ in range(10_000):
        country_draws = rng.integers(0, len(countries), size=len(countries))
        block_draws = rng.integers(0, len(starts), size=math.ceil((high - low + 1) / 10))
        tokens = []
        for block in block_draws:
            tokens.extend(range(starts[int(block)], starts[int(block)] + 10))
        multiplicity = Counter(tokens[:high - low + 1])
        slots = []
        for country_index in country_draws:
            country = countries[int(country_index)]
            observed = [(lookup[country][year], count) for year, count in multiplicity.items() if year in lookup[country]]
            if observed:
                slots.append(sum(value * count for value, count in observed) / sum(count for _, count in observed))
        if len(slots) >= 5:
            values.append(sum(slots) / len(slots))
    expected = [float(d4.np.quantile(values, 0.025)), float(d4.np.quantile(values, 0.975))]
    assert result["R04"]["interval"] == pytest.approx(expected)

    identical = _bootstrap_records()
    for row in identical:
        value = row["points"]["R04"][d4.METRIC_IDS[0]]
        for point in d4.POINTS:
            row["points"][point][d4.METRIC_IDS[0]] = value
    common = d4.bootstrap_intervals(identical, 7, d4.METRIC_IDS[0], replicates=10_000)
    assert len({tuple(item["interval"]) for item in common.values()}) == 1


def test_regret_uses_strict_underperformance_ties_and_signed_break_even():
    records = []
    for index in range(25):
        points = {point: {"real_wealth": 1.0, "real_maximum_drawdown": -0.1, "real_longest_underwater_years": 1} for point in d4.POINTS}
        records.append({
            "country": "AAA", "start_year": 1900 + index, "end_year": 1909 + index,
            "points": points, "annualized_inflation": 0.02,
            "annualized_equity_return": 0.05, "real_equity_maximum_drawdown": -0.2,
            "correlation_state": "POSITIVE_CORRELATION",
        })
    tied = d4._regret_summary(records, "R04", "R06", 25)
    assert tied["underperformance_rate"] == 0
    assert tied["tie_rate"] == 1
    records[0]["points"]["R06"]["real_wealth"] = 0.9
    result = d4._regret_summary(records, "R04", "R06", 25)
    assert result["underperformance_rate"] == pytest.approx(1 / 25)
    assert result["break_even_annualized_premium"]["maximum"] > 0
    assert result["country_statistics"]["AAA"]["drawdown_difference"]["count"] == 25
    assert result["country_statistics"]["AAA"]["break_even_annualized_premium"]["count"] == 25


def test_episode_recovery_matches_frozen_rule():
    assert d4.episode_recovery({1993: 0.0, 1994: -0.10, 1995: 0.20}, (1994,)) == {
        "status": "RECOVERED", "duration_years": 1, "recovery_year": 1995,
    }


def test_first_and_last_windows_are_chronological_with_country_tie_break():
    records = []
    for country, start in (("ZZZ", 1900), ("AAA", 1950)):
        for index in range(30):
            points = {point: {metric: True for metric in d4.METRIC_IDS} for point in d4.POINTS}
            records.append({"country": country, "start_year": start + index, "end_year": start + index + 6, "points": points})
    result = d4._country_rate_summary(records, "R04", d4.METRIC_IDS[0], 30)
    assert result["first_window"] == ["ZZZ", 1900, 1906]
    assert result["last_window"] == ["AAA", 1979, 1985]


def test_content_sanity_exact_extrema_accept_and_one_ulp_reject():
    expected = -0.8841469287872314
    sanity = {
        "eq_tr": {"count": 2263, "minimum": expected, "maximum": 2639074816.0, "negative_count": 619, "zero_count": 2, "positive_count": 1642},
        "bond_tr": {"count": 2295, "minimum": -0.3247416019439697, "maximum": 0.8112969994544983, "negative_count": 375, "zero_count": 0, "positive_count": 1920},
        "bill_rate": {"count": 2351, "minimum": -0.019999999552965164, "maximum": 0.21273300051689148, "negative_count": 71, "zero_count": 0, "positive_count": 2280},
        "cpi": {"count": 2666, "minimum": 1.1503618935597576e-11, "maximum": 226.82521497378832, "negative_count": 0, "zero_count": 0, "positive_count": 2666},
    }
    for point in d4.POINTS:
        sanity[point] = {"count": 0}
        sanity[f"{point}_real"] = {"count": 0}
    d4.validate_content_sanity({}, {}, sanity)
    sanity["eq_tr"]["minimum"] = math.nextafter(expected, -math.inf)
    with pytest.raises(ValueError, match="eq_tr.minimum"):
        d4.validate_content_sanity({}, {}, sanity)


def test_full_history_excludes_empty_countries_as_unavailable():
    panel = {
        "AAA": {2000: _row(), 2001: _row()},
        "CAN": {},
        "IRL": {},
    }
    result = d4.full_history(panel)
    for point in d4.POINTS:
        assert result["aggregate"][point]["eligible_countries"] == ["AAA"]
        assert result["aggregate"][point]["unavailable_countries"] == ["CAN", "IRL"]
        assert result["aggregate"][point]["deepest_real_drawdown"]["count"] == 1
        assert set(result["detail"][point]) == {"AAA"}
