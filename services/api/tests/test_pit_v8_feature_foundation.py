import copy
import json
from datetime import date
from decimal import Decimal

import pytest

from app.fund_policy import pit_v8_feature_foundation as foundation


KEY = b"v8-test-process-key-material-000000000000000000000000"
ORIGIN = "2020-01-31"
HASH1, HASH2, HASH3 = "1" * 64, "2" * 64, "3" * 64


def _row(series, observed, available, value, sequence=1, retrieved="2020-01-31", **extra):
    row = {
        "series_id": series, "observation_date": observed, "available_on": available,
        "retrieved_on": retrieved, "release_id": f"release-{sequence}",
        "release_sequence": sequence, "value": value,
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
        *_monthly("INDPRO", 100), *_monthly("CPIAUCSL", 200),
        _row("DGS10", "2020-01-30", "2020-01-30", Decimal("2.0")),
        _row("T10YIE", "2020-01-30", "2020-01-30", 1),
    ]


def _revisions(start="1900-01-01", end="2020-12-31"):
    return {
        series: {
            "coverage_start": start, "coverage_end": end, "releases_complete": False,
            "sequence_verified": False, "publication_calendar_verified": False,
            "independently_reviewed": False, "evidence_hash": "e" * 64,
        }
        for series in foundation.SUPPORTED_SERIES
    }


def _harness(*, store_id="test-store-001", key_id="test-key-001", today=date(2020, 2, 1)):
    return foundation.create_test_process_foundation(
        key=KEY, key_id=key_id, store_id=store_id,
        activated_on="2019-01-01", retires_on="2030-01-01", today=lambda: today,
    )


def _install(harness, rows=None, *, payload_bytes=None, revisions=None, nonce="nonce-00000001",
             issued="2020-02-01", expires="2021-02-01", retrieved="2020-01-31", key_id="test-key-001"):
    payload = foundation.encode_synthetic_payload(_rows() if rows is None else rows) if payload_bytes is None else payload_bytes
    return harness.install_synthetic_payloads(
        payloads={"payload-1": (payload, retrieved)}, source_registry_hash=HASH1,
        manifest_hash=HASH2, archive_hash=HASH3, manifest_as_of_date="2020-01-31",
        sealed_on="2020-01-31", issued_on=issued, expires_on=expires,
        revision_evidence=_revisions() if revisions is None else revisions, key_id=key_id, nonce=nonce,
    )


def _payload():
    return json.loads(foundation.DEFAULT_PATH.read_text(encoding="utf-8"))


def test_contract_validates_and_all_authority_is_closed():
    assert foundation.load_and_validate_pit_v8_contract() == {
        "valid": True, "status": "withheld_results_blind_candidate", "features": 4,
        "real_series_admitted": 0, "production_resolver_authorized": False,
        "allocation_authorized": False, "trades_authorized": False,
    }


def test_synthetic_process_calculates_candidates_but_admits_nothing():
    harness = _harness()
    handle = _install(harness)
    result = harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert result["candidate_vector_calculated_complete"] is True
    assert result["admitted_vector_complete"] is False
    assert result["features_calculated"] == 4 and result["features_admitted"] == 0
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 400.0
    assert result["ordered_features"]["real_yield"]["candidate_value"] == 100.0
    assert not result["model_use_authorized"] and not result["allocation_authorized"] and not result["trades_authorized"]


def test_production_api_accepts_no_resolver_and_has_no_resolver_installed():
    with pytest.raises(RuntimeError, match="no authorized production"):
        foundation.construct_process_trusted_forecast_features(immutable_dataset_handle="anything", origin=ORIGIN)
    with pytest.raises(TypeError):
        foundation.construct_process_trusted_forecast_features(immutable_dataset_handle="x", origin=ORIGIN, resolver=object())


def test_resolver_and_harness_are_final_and_direct_construction_is_guarded():
    with pytest.raises(TypeError, match="final"):
        class Attack(foundation._FinalResolver):
            pass
    with pytest.raises(TypeError, match="private"):
        foundation._FinalResolver(object(), object(), lambda *_: None, lambda *_: None, lambda *_: None)
    with pytest.raises(TypeError, match="final"):
        class HarnessAttack(foundation.SyntheticProcessHarness):
            pass
    with pytest.raises(TypeError, match="factory capability"):
        foundation._build_process_boundary(
            factory_guard=object(), environment="test", initial_key_id="test-key-999",
            initial_key=KEY, activated_on="2019-01-01", retires_on="2030-01-01",
            today=lambda: date(2020, 2, 1), store_id="test-store-999",
        )


def test_no_mutable_global_resolver_registry_exists():
    assert not any("RESOLVER" in name and isinstance(value, (dict, set, list)) for name, value in vars(foundation).items())
    assert "_TRUSTED_RESOLVERS" not in vars(foundation)


def test_handle_is_store_bound_and_cross_store_replay_fails():
    first, second = _harness(store_id="test-store-001"), _harness(store_id="test-store-002")
    handle = _install(first)
    with pytest.raises(ValueError, match="unknown"):
        second.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_single_use_nonce_replay_fails():
    harness = _harness()
    handle = _install(harness)
    harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    with pytest.raises(ValueError, match="nonce replay"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_duplicate_nonce_or_handle_at_issuance_fails():
    harness = _harness()
    _install(harness)
    with pytest.raises(ValueError, match="replay at issuance"):
        _install(harness)


def test_handle_and_key_revocation_fail_closed():
    harness = _harness()
    handle = _install(harness)
    harness.revoke_handle(handle)
    with pytest.raises(ValueError, match="revoked"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    harness = _harness()
    handle = _install(harness)
    harness.revoke_key("test-key-001")
    with pytest.raises(ValueError, match="inactive or revoked"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_rotation_uses_distinct_key_identity_and_retirement_window():
    harness = _harness()
    harness.rotate_key(key_id="test-key-002", key=b"second-v8-test-key-material-000000000000000000000", activated_on="2020-01-01", retires_on="2031-01-01")
    handle = _install(harness, key_id="test-key-002", nonce="nonce-00000002")
    assert ":test-key-002:" in handle
    assert harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)["features_calculated"] == 4
    with pytest.raises(ValueError, match="lifecycle"):
        harness.rotate_key(key_id="test-key-003", key=KEY, activated_on="2030-01-01", retires_on="2020-01-01")


@pytest.mark.parametrize("today,message", [(date(2018, 1, 1), "inactive"), (date(2031, 1, 1), "inactive")])
def test_key_activation_and_retirement_are_enforced(today, message):
    harness = _harness(today=today)
    handle = _install(harness)
    with pytest.raises(ValueError, match=message):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_handle_expiry_and_origin_expiry_are_enforced():
    harness = _harness(today=date(2022, 1, 1))
    handle = _install(harness)
    with pytest.raises(ValueError, match="currently valid"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    harness = _harness()
    handle = _install(harness, expires="2020-02-15")
    with pytest.raises(ValueError, match="origin exceeds"):
        harness.construct(immutable_dataset_handle=handle, origin="2020-02-29")


def test_payload_not_rows_is_the_installation_surface():
    harness = _harness()
    with pytest.raises(TypeError):
        harness.install_synthetic_payloads(rows=_rows())


def test_noncanonical_malformed_or_wrong_recipe_payload_fails():
    harness = _harness()
    with pytest.raises(ValueError, match="canonical"):
        _install(harness, payload_bytes=b'{ "schema": "x", "rows": [] }')
    wrong_body = json.loads(foundation.encode_synthetic_payload(_rows()).decode("ascii"))
    wrong_body["schema"] = "wrong"
    wrong = foundation._canonical_bytes(wrong_body)
    with pytest.raises(ValueError, match="recipe"):
        _install(_harness(), payload_bytes=wrong)


def test_exact_row_to_payload_provenance_prevents_unrelated_payload_attack():
    unrelated = foundation.encode_synthetic_payload([_row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "1")])
    harness = _harness()
    handle = _install(harness, payload_bytes=unrelated)
    result = harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 100.0
    assert result["features_calculated"] == 1


def test_payload_and_row_retrieval_must_be_identical_and_precede_seal():
    rows = _rows()
    rows[0]["retrieved_on"] = "2020-01-30"
    with pytest.raises(ValueError, match="chronology"):
        _install(_harness(), rows=rows)
    with pytest.raises(ValueError, match="payload retrieval follows seal"):
        _install(_harness(), retrieved="2020-02-01")


@pytest.mark.parametrize("field", ["observation_date", "available_on", "retrieved_on"])
def test_timezone_dates_are_rejected(field):
    rows = _rows()
    rows[0][field] = "2020-02-01T00:30:00+14:00"
    with pytest.raises(ValueError, match="source-local"):
        _install(_harness(), rows=rows)


def test_revision_interval_order_and_origin_containment_are_enforced():
    with pytest.raises(ValueError, match="coverage interval"):
        _install(_harness(), revisions=_revisions("2021-01-01", "2019-01-01"))
    harness = _harness()
    handle = _install(harness, revisions=_revisions("2010-01-01", "2019-12-31"))
    with pytest.raises(ValueError, match="excludes origin"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_revision_admission_cannot_be_promoted_by_fixture():
    revisions = _revisions()
    revisions["INDPRO"]["releases_complete"] = True
    with pytest.raises(ValueError, match="remain unadmitted"):
        _install(_harness(), revisions=revisions)


def test_fixture_cannot_supply_staleness_or_publication_policy():
    with pytest.raises(TypeError):
        _install(_harness(), source_rules={"INDPRO": {"maximum_staleness_days": 1000000}})


def test_governed_staleness_blocks_old_data():
    rows = _rows()
    rows[0].update(observation_date="2020-01-20", available_on="2020-01-20")
    result = _harness()
    handle = _install(result, rows=rows)
    output = result.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    assert output["ordered_features"]["credit_spreads"]["reason"] == "governed_staleness_gate_failed"


def test_equal_release_sequence_conflict_fails_closed():
    rows = _rows()
    conflict = copy.deepcopy(rows[0])
    conflict["value"] = "99"
    rows.append(conflict)
    harness = _harness()
    handle = _install(harness, rows=rows)
    with pytest.raises(ValueError, match="sequence ambiguity"):
        harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)


def test_integer_release_sequence_orders_same_date_revisions():
    rows = _rows()
    rows[0]["release_sequence"] = 9
    rows.append(_row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "10", sequence=10))
    harness = _harness()
    handle = _install(harness, rows=rows)
    assert harness.construct(immutable_dataset_handle=handle, origin=ORIGIN)["ordered_features"]["credit_spreads"]["candidate_value"] == 1000.0


@pytest.mark.parametrize("sequence", [True, 0, -1, "10", 1.5])
def test_release_sequence_must_be_positive_integer(sequence):
    rows = _rows()
    rows[0]["release_sequence"] = sequence
    with pytest.raises(ValueError, match="positive integer"):
        _install(_harness(), rows=rows)


@pytest.mark.parametrize("value", [True, 1.0, "1e3", " 4", Decimal("1E-100000"), Decimal("NaN"), "1000000000001"])
def test_numeric_amplification_and_ambiguous_values_fail(value):
    rows = _rows()
    rows[0]["value"] = value
    with pytest.raises(ValueError, match="value"):
        _install(_harness(), rows=rows)


def test_future_rows_do_not_change_features():
    first = _harness(store_id="test-store-101")
    base_handle = _install(first, nonce="nonce-base-001")
    base = first.construct(immutable_dataset_handle=base_handle, origin=ORIGIN)
    rows = _rows()
    for row in rows:
        row["retrieved_on"] = "2020-02-20"
    rows.append(_row("BAMLH0A0HYM2", "2020-02-01", "2020-02-20", "999", retrieved="2020-02-20"))
    second = foundation.create_test_process_foundation(key=KEY, store_id="test-store-102", today=lambda: date(2020, 2, 21))
    payload = foundation.encode_synthetic_payload(rows)
    handle = second.install_synthetic_payloads(
        payloads={"payload-1": (payload, "2020-02-20")}, source_registry_hash=HASH1, manifest_hash=HASH2,
        archive_hash=HASH3, manifest_as_of_date="2020-02-20", sealed_on="2020-02-20", issued_on="2020-02-21",
        expires_on="2021-02-01", revision_evidence=_revisions(), nonce="nonce-future-01",
    )
    future = second.construct(immutable_dataset_handle=handle, origin=ORIGIN)
    for output in (base, future):
        output.pop("immutable_dataset_handle")
    assert base == future


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.update(purpose="authorize_trading"), "identity or purpose"),
        (lambda p: p["process_trust_contract"].update(mutable_global_resolver_registry=True), "process_trust_contract"),
        (lambda p: p["key_lifecycle_contract"].update(single_use_nonce_replay_ledger=False), "key_lifecycle_contract"),
        (lambda p: p["provenance_contract"].update(caller_supplied_extracted_rows_authorized=True), "provenance_contract"),
        (lambda p: p["governed_series_policy_contract"].update(fixture_supplied_policy_authorized=True), "governed_series_policy_contract"),
        (lambda p: p["revision_and_chronology_contract"].update(ordered_coverage_intervals_required=False), "revision_and_chronology_contract"),
        (lambda p: p["forecast_feature_contract"].update(future_or_t_plus_h_inputs=True), "forecast_feature_contract"),
        (lambda p: p["self_bundle_declaration"].update(current_bundle_accepted=True), "self_bundle_declaration"),
        (lambda p: p["results_blind_boundary"].update(database_rows_accessed=True), "results-blind"),
        (lambda p: p["authority"].update(trades_authorized=True), "authority"),
    ],
)
def test_semantic_rebind_attacks_fail(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(foundation, "CANONICAL_SHA256", foundation.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        foundation.validate_pit_v8_contract(payload)


def test_canonical_mutation_fails_without_rebinding():
    payload = _payload()
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(ValueError, match="canonical content"):
        foundation.validate_pit_v8_contract(payload)
