import copy
import json

import pytest

from app.fund_policy import pit_v5_feature_contract as contract


ORIGIN = "2020-01-31T23:59:59+00:00"


def _payload():
    return json.loads(contract.DEFAULT_PATH.read_text(encoding="utf-8"))


def _row(series, observed, available, value, revision="r1"):
    return {"series_id": series, "observation_date": observed, "available_at": available, "revision_id": revision, "value": value}


def _monthly_rows(series, base):
    return [
        _row(series, "2018-12-01", "2018-12-20T00:00:00Z", base),
        _row(series, "2019-01-01", "2019-01-20T00:00:00Z", base + 1),
        _row(series, "2019-12-01", "2019-12-20T00:00:00Z", base + 12),
        _row(series, "2020-01-01", "2020-01-20T00:00:00Z", base + 14),
    ]


def _complete_rows():
    return [
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T22:00:00Z", 4.0),
        *_monthly_rows("INDPRO", 100.0),
        *_monthly_rows("CPIAUCSL", 200.0),
        _row("DGS10", "2020-01-30", "2020-01-30T22:00:00Z", 2.0),
        _row("T10YIE", "2020-01-30", "2020-01-30T22:00:00Z", 1.5),
    ]


def test_repository_contract_validates_with_all_authority_closed():
    assert contract.load_and_validate_pit_v5_feature_contract() == {
        "valid": True,
        "status": "withheld_results_blind_candidate",
        "features": 4,
        "features_admitted": 0,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_synthetic_time_t_features_follow_exact_formulas():
    result = contract.construct_forecast_origin_features(_complete_rows(), origin=ORIGIN)
    features = result["ordered_features"]
    assert result["candidate_vector_complete"] is True
    assert features["credit_spreads"]["value"] == 400.0
    assert features["growth"]["value"] == pytest.approx(100 * (114 / 101 - 1) - 100 * (112 / 100 - 1))
    assert features["inflation"]["value"] == pytest.approx(100 * (214 / 201 - 1) - 100 * (212 / 200 - 1))
    assert features["real_yield"]["value"] == 50.0
    assert result["model_use_authorized"] is False


def test_future_observation_and_vintage_mutations_cannot_change_origin_vector():
    baseline_rows = _complete_rows()
    baseline = contract.construct_forecast_origin_features(baseline_rows, origin=ORIGIN)
    attacked = copy.deepcopy(baseline_rows)
    attacked.extend([
        _row("BAMLH0A0HYM2", "2020-02-03", "2020-02-03T22:00:00Z", 999999.0),
        _row("INDPRO", "2020-01-01", "2020-02-15T00:00:00Z", -999999.0, "future-revision"),
        _row("CPIAUCSL", "2020-02-01", "2020-02-15T00:00:00Z", "not-even-a-number"),
        _row("DGS10", "2020-01-31", "2020-02-01T00:00:00Z", float("nan")),
        _row("T10YIE", "2099-01-01", "2099-01-02T00:00:00Z", True),
    ])
    assert contract.construct_forecast_origin_features(attacked, origin=ORIGIN) == baseline


def test_latest_known_revision_wins_but_future_revision_is_ignored():
    rows = _complete_rows()
    rows.extend([
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T23:00:00Z", 4.5, "r2"),
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-02-01T00:00:00Z", 99.0, "r3"),
    ])
    result = contract.construct_forecast_origin_features(rows, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["value"] == 450.0


def test_missing_history_and_unsynchronized_legs_abstain_without_fallback():
    rows = [_row("DGS10", "2020-01-30", "2020-01-30T00:00:00Z", 2.0)]
    result = contract.construct_forecast_origin_features(rows, origin=ORIGIN)
    assert result["candidate_vector_complete"] is False
    assert result["ordered_features"]["growth"]["reason"] == "insufficient_contiguous_known_vintage_history"
    assert result["ordered_features"]["real_yield"]["reason"] == "no_common_eligible_observation_date"


@pytest.mark.parametrize(
    "row,message",
    [
        (_row("INDPRO", "2020-01-01", "not-a-time", 1.0), "timezone-aware"),
        (_row("INDPRO", "not-a-date", "2020-01-20T00:00:00Z", 1.0), "ISO calendar date"),
        (_row("INDPRO", "2020-01-01", "2020-01-20T00:00:00Z", float("nan")), "finite real"),
    ],
)
def test_malformed_eligible_rows_fail_closed(row, message):
    with pytest.raises(ValueError, match=message):
        contract.construct_forecast_origin_features([row], origin=ORIGIN)


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.update(status="accepted"), "identity differs"),
        (lambda p: p["bindings"]["successor_factor_binding_v3"].update(role="formula_authority"), "binding identity differs"),
        (lambda p: p["results_blind_boundary"].update(predictor_values_accessed=True), "results-blind boundary differs"),
        (lambda p: p["forecast_origin_contract"].update(t_plus_h_inputs_permitted=True), "forecast-origin semantics differ"),
        (lambda p: p["forecast_origin_contract"].update(latest_revised_value_fallback_permitted=True), "forecast-origin semantics differ"),
        (lambda p: p["input_row_contract"].update(malformed_eligible_row_rule="skip"), "input-row semantics differ"),
        (lambda p: p["ordered_features"][1].update(origin_formula="lead_growth"), "feature semantics differ"),
        (lambda p: p["ordered_features"][2].update(selection="latest_row"), "feature semantics differ"),
        (lambda p: p["ordered_features"][3].update(current_admission=True), "feature semantics differ"),
        (lambda p: p["leakage_prohibitions"].update(horizon_end_inputs="permitted"), "leakage prohibitions differ"),
        (lambda p: p["abstention_and_next_gates"].update(all_four_features_currently_abstain_from_model_use=False), "abstention gates differ"),
        (lambda p: p["authority"].update(outcome_value_access_authorized=True), "authority differs"),
        (lambda p: p["authority"].update(trades_authorized=True), "authority differs"),
    ],
)
def test_semantic_mutations_fail_closed(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(contract, "CANONICAL_SHA256", contract.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        contract.validate_pit_v5_feature_contract(payload)


def test_canonical_mutation_fails_before_semantic_validation():
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        contract.validate_pit_v5_feature_contract(payload)


def test_contract_contains_no_authorized_horizon_or_model_path():
    payload = _payload()
    assert payload["forecast_origin_contract"]["t_plus_h_inputs_permitted"] is False
    assert all(item["current_admission"] is False for item in payload["ordered_features"])
    assert all(value is False for key, value in payload["authority"].items() if key != "feature_contract_candidate_complete")
