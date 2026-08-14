import copy
import json
from dataclasses import replace
from decimal import Decimal

import pytest

from app.fund_policy import pit_v7_feature_foundation as foundation


ORIGIN = "2020-01-31"
REGISTRY = "1" * 64
MANIFEST = "2" * 64
ARCHIVE = "3" * 64
TRUST_ROOT = b"v7-test-trust-root-owned-by-the-fixture-constructor"


def _row(series, observed, available, value, sequence=1, payload_id="payload-1", **extra):
    row = {
        "series_id": series,
        "observation_date": observed,
        "available_on": available,
        "retrieved_on": "2020-02-02",
        "release_id": f"release-{sequence}",
        "release_sequence": sequence,
        "value": value,
        "payload_id": payload_id,
    }
    row.update(extra)
    return row


def _monthly(series, base):
    return [
        _row(series, "2018-12-01", "2018-12-20", base),
        _row(series, "2019-01-01", "2019-01-20", base + 1),
        _row(series, "2019-12-01", "2019-12-20", base + 12),
        _row(series, "2020-01-01", "2020-01-20", base + 14),
    ]


def _rows():
    return [
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "4.00"),
        *_monthly("INDPRO", 100),
        *_monthly("CPIAUCSL", 200),
        _row("DGS10", "2020-01-30", "2020-01-30", Decimal("2.0")),
        _row("T10YIE", "2020-01-30", "2020-01-30", 1),
    ]


def _rules():
    return {
        "BAMLH0A0HYM2": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5},
        "INDPRO": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 45},
        "CPIAUCSL": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 45},
        "DGS10": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5},
        "T10YIE": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5},
    }


def _revisions():
    return {
        series: {
            "coverage_start": "1900-01-01",
            "coverage_end": "2020-01-31",
            "releases_complete": False,
            "sequence_verified": False,
            "publication_calendar_verified": False,
            "independently_reviewed": False,
        }
        for series in foundation.SUPPORTED_SERIES
    }


def _store(rows=None, *, rules=None, revisions=None, sealed="2020-02-03", payloads=None):
    store = foundation.TrustedInMemoryManifestStore(trust_root=TRUST_ROOT)
    handle = store.install_synthetic_fixture(
        rows=_rows() if rows is None else rows,
        payloads={"payload-1": (b"synthetic payload bytes", "2020-02-02")} if payloads is None else payloads,
        source_registry_hash=REGISTRY,
        manifest_hash=MANIFEST,
        archive_hash=ARCHIVE,
        manifest_as_of_date="2020-02-02",
        sealed_at_date=sealed,
        source_rules=_rules() if rules is None else rules,
        revision_evidence=_revisions() if revisions is None else revisions,
    )
    return store, handle


def _result(store, handle):
    return foundation.construct_trusted_forecast_features(
        immutable_dataset_handle=handle,
        trusted_resolver=store,
        origin=ORIGIN,
    )


def _payload():
    return json.loads(foundation.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_contract_validates_and_every_real_authority_is_closed():
    assert foundation.load_and_validate_pit_v7_contract() == {
        "valid": True,
        "status": "withheld_results_blind_candidate",
        "features": 4,
        "real_series_admitted": 0,
        "production_resolver_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_trusted_fixture_calculates_candidates_but_admits_nothing():
    store, handle = _store()
    result = _result(store, handle)
    assert result["candidate_vector_calculated_complete"] is True
    assert result["admitted_vector_complete"] is False
    assert result["features_calculated"] == 4
    assert result["features_admitted"] == 0
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 400.0
    assert result["ordered_features"]["real_yield"]["candidate_value"] == 100.0
    assert all(item["reason"] == "trusted_revision_evidence_unadmitted" for item in result["ordered_features"].values())
    assert not result["model_use_authorized"] and not result["allocation_authorized"] and not result["trades_authorized"]


def test_feature_caller_accepts_only_handle_and_resolver_not_rows_or_lineage():
    store, handle = _store()
    with pytest.raises(TypeError):
        foundation.construct_trusted_forecast_features(
            immutable_dataset_handle=handle,
            trusted_resolver=store,
            origin=ORIGIN,
            rows=_rows(),
        )
    with pytest.raises(ValueError, match="not in the trusted store"):
        _result(store, "pitv7:synthetic:" + "9" * 64)


def test_untrusted_duck_typed_resolver_cannot_self_assert_verification():
    store, handle = _store()

    class WrongHandleResolver:
        def resolve(self, immutable_handle):
            return replace(store.resolve(handle), immutable_handle="pitv7:synthetic:" + "8" * 64)

        def verify(self, resolution):
            return True

    with pytest.raises(ValueError, match="trust capability"):
        foundation.construct_trusted_forecast_features(
            immutable_dataset_handle=handle,
            trusted_resolver=WrongHandleResolver(),
            origin=ORIGIN,
        )


def test_payload_or_descriptor_tampering_breaks_constructor_owned_attestation():
    store, handle = _store()
    original = store.resolve(handle)

    bad_payload = replace(
        original,
        payload_evidence=(foundation.PayloadEvidence("payload-1", b"tampered", "2020-02-02"),),
    )
    with pytest.raises(ValueError, match="attestation"):
        foundation._validate_trusted_resolution(store, bad_payload)
    descriptor = copy.deepcopy(original.descriptor)
    descriptor["manifest_hash"] = "9" * 64
    with pytest.raises(ValueError, match="attestation"):
        foundation._validate_trusted_resolution(store, replace(original, descriptor=descriptor))


@pytest.mark.parametrize("field", ["available_on", "retrieved_on"])
def test_timezone_bearing_dates_are_rejected_without_utc_rollback(field):
    rows = _rows()
    rows[0][field] = "2020-02-01T00:30:00+14:00"
    with pytest.raises(ValueError, match="source-local calendar date"):
        _store(rows)


def test_validated_integer_release_sequence_orders_equal_date_revisions():
    rows = _rows()
    rows[0]["value"] = "9"
    rows[0]["release_sequence"] = 9
    rows[0]["release_id"] = "release-9"
    rows.insert(1, _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "10", sequence=10))
    store, handle = _store(rows)
    assert _result(store, handle)["ordered_features"]["credit_spreads"]["candidate_value"] == 1000.0


@pytest.mark.parametrize("sequence", [True, 0, -1, "10", 1.5])
def test_release_sequence_must_be_a_positive_integer(sequence):
    rows = _rows()
    rows[0]["release_sequence"] = sequence
    with pytest.raises(ValueError, match="positive integer"):
        _store(rows)


def test_equal_date_equal_sequence_conflict_fails_closed():
    rows = _rows()
    conflict = copy.deepcopy(rows[0])
    conflict["value"] = "99"
    rows.append(conflict)
    store, handle = _store(rows)
    with pytest.raises(ValueError, match="equal-date equal-sequence"):
        _result(store, handle)


def test_identical_duplicates_are_deterministic():
    rows = _rows()
    rows.append(copy.deepcopy(rows[0]))
    first_store, first_handle = _store(rows)
    second_store, second_handle = _store(list(reversed(rows)))
    first = _result(first_store, first_handle)
    second = _result(second_store, second_handle)
    first.pop("immutable_dataset_handle")
    second.pop("immutable_dataset_handle")
    assert first == second


@pytest.mark.parametrize(
    "mutation,message",
    [
        (lambda rows, rules: rows[0].update(available_on="2020-01-29"), "publication"),
        (lambda rows, rules: rows[0].update(retrieved_on="2020-02-04"), "seal"),
        (lambda rows, rules: rules["BAMLH0A0HYM2"].update(minimum_publication_lag_days=2), "publication"),
    ],
)
def test_publication_retrieval_and_seal_chronology_fail_closed(mutation, message):
    rows, rules = _rows(), _rules()
    mutation(rows, rules)
    store, handle = _store(rows, rules=rules)
    with pytest.raises(ValueError, match=message):
        _result(store, handle)


def test_seal_must_follow_manifest_and_payload_retrieval():
    store, handle = _store(sealed="2020-02-01")
    with pytest.raises(ValueError, match="seal predates"):
        _result(store, handle)


def test_source_staleness_blocks_calculation_not_just_admission():
    rules = _rules()
    rules["BAMLH0A0HYM2"]["maximum_staleness_days"] = 0
    store, handle = _store(rules=rules)
    with pytest.raises(ValueError, match="source rule values"):
        _result(store, handle)
    rules["BAMLH0A0HYM2"]["maximum_staleness_days"] = 1
    rows = _rows()
    rows[0].update(observation_date="2020-01-20", available_on="2020-01-20")
    store, handle = _store(rows, rules=rules)
    result = _result(store, handle)
    assert result["ordered_features"]["credit_spreads"]["reason"] == "source_staleness_gate_failed"
    assert result["candidate_vector_calculated_complete"] is False
    assert result["admitted_vector_complete"] is False


def test_payload_evidence_must_be_exact_and_every_declared_payload_used():
    rows = _rows()
    rows[0]["payload_id"] = "missing"
    store, handle = _store(rows)
    with pytest.raises(ValueError, match="payload_id"):
        _result(store, handle)
    payloads = {
        "payload-1": (b"synthetic payload bytes", "2020-02-02"),
        "unused": (b"unused bytes", "2020-02-02"),
    }
    store, handle = _store(payloads=payloads)
    with pytest.raises(ValueError, match="not used exactly"):
        _result(store, handle)


@pytest.mark.parametrize(
    "value",
    [
        True,
        1.0,
        "1e3",
        " 4",
        "4 ",
        "0.0000000000001",
        "1000000000001",
        Decimal("1E-100000"),
        Decimal("1234567890123456789012345"),
        Decimal("NaN"),
    ],
)
def test_numeric_amplification_nonfinite_and_ambiguous_forms_fail_before_rendering(value):
    rows = _rows()
    rows[0]["value"] = value
    with pytest.raises(ValueError, match="value"):
        _store(rows)


@pytest.mark.parametrize(
    "value,rendered",
    [
        (Decimal("1000.000"), "1000"),
        ("0.000000000001", "0.000000000001"),
        (-4, "-4"),
    ],
)
def test_bounded_numbers_are_canonical(value, rendered):
    _, actual = foundation.canonical_number(value)
    assert actual == rendered


def test_revision_admission_is_evidence_derived_and_real_series_cannot_be_promoted():
    revisions = _revisions()
    revisions["INDPRO"]["releases_complete"] = True
    store, handle = _store(revisions=revisions)
    with pytest.raises(ValueError, match="remain unadmitted"):
        _result(store, handle)


def test_future_rows_with_valid_trusted_evidence_do_not_change_origin_features():
    rows = _rows()
    baseline_store, baseline_handle = _store(rows)
    baseline = _result(baseline_store, baseline_handle)
    rows.append(_row("BAMLH0A0HYM2", "2020-02-01", "2020-02-20", "999", retrieved_on="2020-02-21"))
    future_store, future_handle = _store(rows, sealed="2020-02-22")
    future = _result(future_store, future_handle)
    for result in (baseline, future):
        result.pop("immutable_dataset_handle")
    assert baseline == future


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.update(purpose="production_trading"), "identity or purpose"),
        (lambda p: p["bindings"].pop("pit_v6_adapter"), "binding registry"),
        (lambda p: p["trusted_resolution_contract"].update(caller_supplied_descriptor_lineage_or_rows_authorized=True), "trusted_resolution_contract"),
        (lambda p: p["trusted_descriptor_contract"].update(date_rule="UTC rollback allowed"), "trusted_descriptor_contract"),
        (lambda p: p["row_contract"].update(numeric_rule="unbounded"), "row_contract"),
        (lambda p: p["source_gate_contract"].update(current_real_series_state="admitted"), "source_gate_contract"),
        (lambda p: p["forecast_feature_contract"]["formulas"].update(growth="uses_t_plus_h"), "forecast_feature_contract"),
        (lambda p: p["forecast_feature_contract"].update(candidate_and_admission_completeness_are_distinct=False), "forecast_feature_contract"),
        (lambda p: p["bundle_closure"].update(current_bundle_accepted=True), "bundle_closure"),
        (lambda p: p["results_blind_boundary"].pop("database_rows_accessed"), "results-blind"),
        (lambda p: p["authority"].pop("orders_authorized"), "authority"),
        (lambda p: p["authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_every_semantic_section_fails_after_legitimate_canonical_rebinding(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(foundation, "CANONICAL_SHA256", foundation.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        foundation.validate_pit_v7_contract(payload)


def test_canonical_mutation_fails_without_rebinding():
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        foundation.validate_pit_v7_contract(payload)
