import copy
import hashlib
import json
import math
from datetime import date

import pytest

from app.fund_policy.transition_aware_allocation_t1_macro import (
    construct_macro_features, fifth_weekday_after_month, parse_intervals,
    validate_label_free_panel, values_known_at,
)
from scripts import construct_transition_macro_features_v1 as runner


def test_fifth_weekday_uses_weekdays_without_holiday_adjustment():
    assert fifth_weekday_after_month("2026-07") == date(2026, 8, 7)


def test_unique_interval_and_missing_value_semantics():
    rows = [
        {"observation_date": "2020-01-01", "realtime_start": "2020-02-01", "realtime_end": "2020-03-01", "value": "100"},
        {"observation_date": "2020-01-01", "realtime_start": "2020-03-02", "realtime_end": "9999-12-31", "value": "."},
    ]
    parsed = parse_intervals(rows, "INDPRO")
    assert values_known_at(parsed, date(2020, 2, 15))[date(2020, 1, 1)] == 100
    assert values_known_at(parsed, date(2020, 4, 1)) == {}


def test_same_day_publication_is_conservatively_unavailable():
    interval = [(date(2020, 1, 1), date(2020, 2, 15), date(9999, 12, 31), 100.0)]
    assert values_known_at(interval, date(2020, 2, 15)) == {}
    assert values_known_at(interval, date(2020, 2, 16))[date(2020, 1, 1)] == 100.0


def test_future_observation_is_not_known():
    interval = [(date(2020, 3, 1), date(2020, 1, 1), date(9999, 12, 31), 100.0)]
    assert values_known_at(interval, date(2020, 2, 15)) == {}


def test_ambiguous_interval_fails_closed():
    intervals = [
        (date(2020, 1, 1), date(2020, 2, 1), date(2020, 3, 1), 1.0),
        (date(2020, 1, 1), date(2020, 2, 15), date(2020, 3, 1), 2.0),
    ]
    with pytest.raises(ValueError, match="ambiguous"):
        values_known_at(intervals, date(2020, 2, 20))


def _monthly_series(start_year, start_month, count, base):
    rows = []
    year, month = start_year, start_month
    for index in range(count):
        observed = date(year, month, 1)
        rows.append((observed, observed, date(9999, 12, 31), base + index))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return rows


def test_exact_transforms_and_freshness():
    monthly = _monthly_series(2019, 1, 30, 100.0)
    daily = [
        (date(2021, 6, 4), date(2021, 6, 4), date(9999, 12, 31), 3.0),
    ]
    breakeven = [
        (date(2021, 6, 4), date(2021, 6, 4), date(9999, 12, 31), 2.0),
    ]
    result = construct_macro_features(
        {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": daily, "T10YIE": breakeven},
        origin_month="2021-05",
    )
    assert result["complete"] is True
    assert result["features"]["real_yield"] == pytest.approx(0.01)
    assert result["features"]["growth_12m"] is not None
    assert result["features"]["inflation_acceleration"] is not None


def test_exact_transform_values():
    monthly = _monthly_series(2019, 1, 30, 100.0)
    result = construct_macro_features(
        {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": [], "T10YIE": []},
        origin_month="2021-05",
    )
    assert result["features"]["growth_12m"] == pytest.approx(math.log(128 / 116))
    assert result["features"]["growth_acceleration"] == pytest.approx(math.log(128 / 125) - math.log(125 / 122))
    assert result["features"]["inflation_12m"] == pytest.approx(128 / 116 - 1)
    assert result["features"]["inflation_acceleration"] == pytest.approx((128 / 116 - 1) - (122 / 110 - 1))


def test_stale_macro_values_make_origin_incomplete():
    monthly = _monthly_series(2018, 1, 24, 100.0)
    daily = [(date(2020, 1, 1), date(2020, 1, 1), date(9999, 12, 31), 2.0)]
    result = construct_macro_features(
        {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": daily, "T10YIE": daily},
        origin_month="2021-05",
    )
    assert result["complete"] is False
    assert result["features"]["real_yield"] is None


def test_monthly_freshness_three_month_boundary():
    three_months = _monthly_series(2018, 1, 38, 100.0)
    four_months = _monthly_series(2018, 1, 37, 100.0)
    sources = lambda monthly: {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": [], "T10YIE": []}
    assert construct_macro_features(sources(three_months), origin_month="2021-05")["complete"] is True
    assert construct_macro_features(sources(four_months), origin_month="2021-05")["complete"] is False


def test_real_yield_ten_day_diagnostic_boundary():
    monthly = _monthly_series(2019, 1, 30, 100.0)
    def result(observed):
        daily = [(observed, observed, date(9999, 12, 31), 2.0)]
        return construct_macro_features(
            {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": daily, "T10YIE": daily},
            origin_month="2021-05",
        )
    assert result(date(2021, 5, 28))["real_yield_diagnostic_available"] is True
    assert result(date(2021, 5, 27))["real_yield_diagnostic_available"] is False


def test_real_yield_is_diagnostic_and_does_not_control_completeness():
    monthly = _monthly_series(2019, 1, 30, 100.0)
    result = construct_macro_features(
        {"INDPRO": monthly, "CPIAUCSL": monthly, "DGS10": [], "T10YIE": []},
        origin_month="2021-05",
    )
    assert result["complete"] is True
    assert result["real_yield_diagnostic_available"] is False


def test_label_free_validator_rejects_results_and_open_authority():
    authority = {name: False for name in (
        "labels", "outcomes", "model_fit", "selection",
        "allocation", "deployment", "orders", "trades",
    )}
    base = {"rows": [{"month": "2020-01"}], "authority": authority}
    validate_label_free_panel(base)
    with pytest.raises(ValueError, match="prohibited"):
        validate_label_free_panel({**base, "rows": [{"label": "x"}]})
    with pytest.raises(ValueError, match="prohibited"):
        validate_label_free_panel({**base, "rows": [{"nested": {"outcome": 1}}]})
    with pytest.raises(ValueError, match="authority"):
        validate_label_free_panel({**base, "authority": {"labels": True}})


def test_runner_authentication_rejects_each_file_substitution(tmp_path):
    bindings = {}
    expected = {}
    for name in ("freeze", "market_file", "materialization", "source_review", *runner.SERIES):
        path = tmp_path / name
        path.write_bytes(f"accepted-{name}".encode("ascii"))
        bindings[name] = path
        expected[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    runner.authenticate_files(bindings, expected)
    for name, path in bindings.items():
        original = path.read_bytes()
        path.write_bytes(b"substituted")
        with pytest.raises(ValueError, match=name):
            runner.authenticate_files(bindings, expected)
        path.write_bytes(original)


def _market_panel():
    return json.loads(runner.MARKET.read_text(encoding="ascii"))


def _reseal_market(market, monkeypatch):
    payload = {key: value for key, value in market.items() if key != "panel_sha256"}
    digest = runner.canonical_hash(payload)
    market["panel_sha256"] = digest
    monkeypatch.setitem(runner.EXPECTED, "market_panel", digest)


def test_runner_rejects_embedded_market_digest_mismatch():
    market = _market_panel()
    market["panel_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="self-hash"):
        runner.validate_market_panel(market)


@pytest.mark.parametrize("mutation,error", [
    ("artifact", "identity"), ("authority", "identity"),
    ("duplicate_month", "ordered"), ("unordered_month", "ordered"),
    ("row_schema", "schema"),
])
def test_runner_rejects_market_contract_mutations(mutation, error, monkeypatch):
    market = copy.deepcopy(_market_panel())
    if mutation == "artifact":
        market["artifact"] = "wrong"
    elif mutation == "authority":
        market["authority"]["labels"] = True
    elif mutation == "duplicate_month":
        market["rows"][1]["month"] = market["rows"][0]["month"]
    elif mutation == "unordered_month":
        market["rows"][0], market["rows"][1] = market["rows"][1], market["rows"][0]
    else:
        market["rows"][0]["unexpected"] = 1
    _reseal_market(market, monkeypatch)
    with pytest.raises(ValueError, match=error):
        runner.validate_market_panel(market)


def test_runner_rejects_materialization_series_hash_change():
    manifest = json.loads(runner.MATERIALIZATION.read_text(encoding="ascii"))
    expected = dict(runner.EXPECTED)
    runner.validate_materialization_manifest(manifest, expected)
    expected[runner.SERIES[0]] = "0" * 64
    with pytest.raises(ValueError, match="materialization"):
        runner.validate_materialization_manifest(manifest, expected)
