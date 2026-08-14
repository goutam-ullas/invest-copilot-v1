import copy
import json
from decimal import Decimal

import pytest

from app.fund_policy import pit_v6_feature_adapter as adapter


ORIGIN = "2020-01-31"
REGISTRY = "1" * 64
MANIFEST = "2" * 64
ARCHIVE = "3" * 64
PAYLOAD = "4" * 64


def _row(series, observed, available, value, revision="r1", **extra):
    row = {
        "research_profile_id": adapter.RESEARCH_PROFILE_ID, "source_registry_hash": REGISTRY,
        "source_id": "fred_alfred", "series_id": series, "observation_date": observed,
        "available_at": available, "retrieved_at": "2020-03-01T00:00:00+00:00",
        "release_id": "release-1", "revision_id": revision, "value": value,
        "source_payload_hash": PAYLOAD,
    }
    row.update(extra)
    return row


def _monthly(series, base):
    return [
        _row(series, "2018-12-01", "2018-12-20T15:00:00Z", base),
        _row(series, "2019-01-01", "2019-01-20T15:00:00Z", base + 1),
        _row(series, "2019-12-01", "2019-12-20T15:00:00Z", base + 12),
        _row(series, "2020-01-01", "2020-01-20T15:00:00Z", base + 14),
    ]


def _rows():
    return [
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T22:00:00Z", "4.00"),
        *_monthly("INDPRO", Decimal("100")), *_monthly("CPIAUCSL", 200),
        _row("DGS10", "2020-01-30", "2020-01-30T22:00:00Z", Decimal("2.0")),
        _row("T10YIE", "2020-01-30", "2020-01-30T22:00:00Z", 1.5),
    ]


def _seal(rows):
    return adapter.seal_synthetic_descriptor(rows, source_registry_hash=REGISTRY, manifest_hash=MANIFEST, archive_file_sha256=ARCHIVE)


def _payload():
    return json.loads(adapter.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_contract_validates_and_all_authority_is_closed():
    assert adapter.load_and_validate_pit_v6_contract() == {
        "valid": True, "status": "withheld_results_blind_candidate", "features": 4,
        "features_admitted": 0, "production_data_authorized": False,
        "allocation_authorized": False, "trades_authorized": False,
    }


def test_sealed_synthetic_adapter_canonicalizes_string_decimal_int_and_float():
    rows = _rows()
    result = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    assert result["candidate_vector_complete"] is True
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 400.0
    assert result["ordered_features"]["growth"]["candidate_value"] == pytest.approx(100 * (114 / 101 - 1) - 100 * (112 / 100 - 1))
    assert result["ordered_features"]["inflation"]["candidate_value"] == pytest.approx(100 * (214 / 201 - 1) - 100 * (212 / 200 - 1))
    assert result["ordered_features"]["real_yield"]["candidate_value"] == 50.0
    assert result["features_admitted"] == 0
    assert all(not item["model_admitted"] and item["reason"].startswith("revision_admission_blocked") for item in result["ordered_features"].values())


@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf"), Decimal("NaN"), "1e3", " 4", "4 ", "1000000000001"])
def test_unsafe_numeric_representations_fail_before_construction(value):
    rows = [_row("INDPRO", "2020-01-01", "2020-01-20T00:00:00Z", value)]
    with pytest.raises(ValueError, match="value"):
        _seal(rows)


@pytest.mark.parametrize("value,canonical", [(Decimal("1E+3"), "1000"), (0.0000001, "0.0000001")])
def test_native_numeric_types_are_rendered_as_plain_canonical_decimals(value, canonical):
    number, rendered = adapter.canonical_number(value)
    assert number == Decimal(canonical)
    assert rendered == canonical


def test_identical_immutable_duplicates_are_deterministic_across_order_and_retrieval_time():
    rows = _rows()
    duplicate = copy.deepcopy(rows[0])
    duplicate["retrieved_at"] = "2020-02-15T00:00:00Z"
    attacked = [duplicate, *rows]
    first = adapter.construct_sealed_forecast_features(_seal(attacked), attacked, origin=ORIGIN)
    reversed_rows = list(reversed(attacked))
    second = adapter.construct_sealed_forecast_features(_seal(reversed_rows), reversed_rows, origin=ORIGIN)
    assert first == second


def test_conflicting_exact_duplicate_hard_fails_independent_of_order():
    rows = _rows()
    conflict = copy.deepcopy(rows[0])
    conflict["value"] = "9"
    attacked = [*rows, conflict]
    descriptor = _seal(attacked)
    with pytest.raises(ValueError, match="conflicting exact duplicate"):
        adapter.construct_sealed_forecast_features(descriptor, attacked, origin=ORIGIN)
    reversed_rows = list(reversed(attacked))
    with pytest.raises(ValueError, match="conflicting exact duplicate"):
        adapter.construct_sealed_forecast_features(_seal(reversed_rows), reversed_rows, origin=ORIGIN)


def test_post_operation_bounds_fail_the_entire_vector():
    rows = _rows()
    rows[0]["value"] = "1000000000000"
    with pytest.raises(ValueError, match="computed feature"):
        adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)


@pytest.mark.parametrize("mutation,message", [
    (lambda row: row.update(observation_date="2020-02-01", available_at="2020-01-01T00:00:00Z"), "temporal order"),
    (lambda row: row.update(available_at="2020-02-01T00:00:00Z", retrieved_at="2020-01-31T00:00:00Z"), "temporal order"),
    (lambda row: row.update(research_profile_id="wrong"), "research_profile_id"),
    (lambda row: row.update(source_registry_hash="5" * 64), "source_registry_hash"),
    (lambda row: row.update(source_payload_hash="5" * 64), "allowlist"),
])
def test_lineage_and_temporal_attacks_fail_closed(mutation, message):
    rows = _rows()
    descriptor = _seal(rows)
    mutation(rows[0])
    with pytest.raises(ValueError, match=message):
        adapter.construct_sealed_forecast_features(descriptor, rows, origin=ORIGIN)


@pytest.mark.parametrize("column", ["outcome_return", "label", "target_value", "portfolio_pnl", "future_return"])
def test_outcome_like_extra_columns_are_exactly_prohibited(column):
    rows = _rows()
    rows[0][column] = 1
    with pytest.raises(ValueError, match="prohibited"):
        _seal(rows)


def test_missing_and_innocuous_extra_columns_also_fail_exact_schema():
    rows = _rows()
    del rows[0]["release_id"]
    with pytest.raises(ValueError, match="schema"):
        _seal(rows)
    rows = _rows()
    rows[0]["note"] = "no"
    with pytest.raises(ValueError, match="schema"):
        _seal(rows)


def test_date_granular_availability_ignores_intraday_precision():
    rows = _rows()
    rows[0]["observation_date"] = ORIGIN
    rows[0]["available_at"] = "2020-01-31T23:59:59-11:00"
    # UTC normalization makes this 2020-02-01 and therefore unavailable at Jan month-end.
    result = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_calculated"] is False


def test_valid_resealed_future_rows_are_invariant_but_malformed_future_rows_fail():
    rows = _rows()
    baseline = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    future = _row("BAMLH0A0HYM2", "2020-02-01", "2020-02-20T00:00:00Z", "999999")
    attacked = [*rows, future]
    assert adapter.construct_sealed_forecast_features(_seal(attacked), attacked, origin=ORIGIN) == baseline
    malformed = copy.deepcopy(attacked)
    malformed[-1]["available_at"] = "bad"
    with pytest.raises(ValueError, match="timezone-aware"):
        _seal(malformed)


def test_descriptor_tampering_and_unsealed_rows_fail():
    rows = _rows()
    descriptor = _seal(rows)
    descriptor["owner_profile_id"] = "someone_else"
    with pytest.raises(ValueError, match="owner or research"):
        adapter.construct_sealed_forecast_features(descriptor, rows, origin=ORIGIN)
    descriptor = _seal(rows)
    rows[0]["value"] = "5"
    with pytest.raises(ValueError, match="row or dataset hash"):
        adapter.construct_sealed_forecast_features(descriptor, rows, origin=ORIGIN)


def test_all_revision_states_and_features_remain_blocked():
    payload = _payload()
    assert payload["revision_admission"]["current_by_series"] == adapter.CURRENT_REVISION_STATES
    assert "admitted_complete" not in adapter.CURRENT_REVISION_STATES.values()
    assert payload["revision_admission"]["all_four_features_currently_abstain"] is True
    assert payload["authority"]["sealed_production_dataset_consumption_authorized"] is False


@pytest.mark.parametrize("mutate,message", [
    (lambda p: p.update(status="accepted"), "identity differs"),
    (lambda p: p["bindings"].pop("pit_v5_independent_review"), "binding registry"),
    (lambda p: p["stale_review_disclosure"].update(prior_review_is_current_bundle_approval=True), "stale-review"),
    (lambda p: p["sealed_dataset_descriptor_contract"].update(synthetic_rule="production_allowed"), "descriptor contract"),
    (lambda p: p["row_contract"].update(exact_allowed_schema=["value"]), "row contract"),
    (lambda p: p["forecast_origin_contract"].update(t_plus_h_input=True), "origin contract"),
    (lambda p: p["revision_admission"]["current_by_series"].update(INDPRO="admitted_complete"), "revision admission"),
    (lambda p: p["feature_contract"]["calculation_bounds"].update(maximum_absolute_feature="Infinity"), "feature contract"),
    (lambda p: p["results_blind_boundary"].update(database_rows_read=True), "results-blind"),
    (lambda p: p["authority"].update(trades_authorized=True), "authority"),
])
def test_semantic_mutations_fail_even_after_canonical_rebinding(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(adapter, "CANONICAL_SHA256", adapter.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        adapter.validate_pit_v6_contract(payload)


def test_canonical_mutation_fails_closed():
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        adapter.validate_pit_v6_contract(payload)
