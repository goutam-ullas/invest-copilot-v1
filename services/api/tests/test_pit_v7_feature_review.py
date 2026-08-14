from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace

import pytest

from app.fund_policy import pit_v7_feature_foundation as foundation
from app.fund_policy import pit_v7_feature_review as review


ORIGIN = "2020-01-31"
TRUST_ROOT = b"independent-v7-review-synthetic-trust-root"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _row(series: str, observed: str, available: str, value: object) -> dict:
    return {
        "series_id": series,
        "observation_date": observed,
        "available_on": available,
        "retrieved_on": "2020-02-02",
        "release_id": "release-1",
        "release_sequence": 1,
        "value": value,
        "payload_id": "payload-1",
    }


def _monthly(series: str, base: int) -> list[dict]:
    return [
        _row(series, "2018-12-01", "2018-12-20", base),
        _row(series, "2019-01-01", "2019-01-20", base + 1),
        _row(series, "2019-12-01", "2019-12-20", base + 12),
        _row(series, "2020-01-01", "2020-01-20", base + 14),
    ]


def _rows() -> list[dict]:
    return [
        _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30", "4"),
        *_monthly("INDPRO", 100),
        *_monthly("CPIAUCSL", 200),
        _row("DGS10", "2020-01-30", "2020-01-30", "2"),
        _row("T10YIE", "2020-01-30", "2020-01-30", "1"),
    ]


def _rules(maximum_staleness: int = 45) -> dict:
    return {
        series: {
            "minimum_publication_lag_days": 0,
            "maximum_staleness_days": 5 if series in {"BAMLH0A0HYM2", "DGS10", "T10YIE"} else maximum_staleness,
        }
        for series in foundation.SUPPORTED_SERIES
    }


def _revisions() -> dict:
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


def _store(
    rows: list[dict] | None = None,
    *,
    trust_root: bytes = TRUST_ROOT,
    rules: dict | None = None,
    revisions: dict | None = None,
    payload: bytes = b"synthetic payload bytes",
) -> tuple[foundation.TrustedInMemoryManifestStore, str]:
    store = foundation.TrustedInMemoryManifestStore(trust_root=trust_root)
    handle = store.install_synthetic_fixture(
        rows=_rows() if rows is None else rows,
        payloads={"payload-1": (payload, "2020-02-02")},
        source_registry_hash="1" * 64,
        manifest_hash="2" * 64,
        archive_hash="3" * 64,
        manifest_as_of_date="2020-02-02",
        sealed_at_date="2020-02-03",
        source_rules=_rules() if rules is None else rules,
        revision_evidence=_revisions() if revisions is None else revisions,
    )
    return store, handle


def _result(store: object, handle: str, origin: str = ORIGIN) -> dict:
    return foundation.construct_trusted_forecast_features(
        immutable_dataset_handle=handle,
        trusted_resolver=store,
        origin=origin,
    )


def _semantic_mutation(monkeypatch, mutate, message: str) -> None:
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v7_feature_review(payload)


def test_repository_review_validates_and_rejects_v7_foundation():
    assert review.load_and_validate_pit_v7_feature_review() == {
        "valid": True,
        "verdict": "v7_rejected_as_trusted_results_blind_feature_foundation",
        "P1_findings": 5,
        "P2_findings": 2,
        "successor_gates_unmet": 6,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_all_exact_bundle_and_upstream_bindings_match_bytes():
    assert len(review.EXPECTED_BINDINGS) == 11
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_v7_files_are_unchanged():
    payload = _payload()
    assert payload["additive_review_only"] is True
    for name in ("pit_v7_contract", "pit_v7_foundation", "pit_v7_tests"):
        binding = payload["bindings"][name]
        assert hashlib.sha256((review.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_registered_caller_controlled_subclass_can_forge_attestation_and_lineage():
    base, handle = _store()

    class CallerControlledResolver(foundation.TrustedInMemoryManifestStore):
        def __init__(self):
            super().__init__(trust_root=b"x" * 32)

        def resolve(self, immutable_handle):
            resolution = base.resolve(immutable_handle)
            descriptor = copy.deepcopy(resolution.descriptor)
            descriptor["manifest_hash"] = "9" * 64
            return replace(resolution, descriptor=descriptor, resolver_attestation="0" * 64)

        def verify(self, resolution):
            return True

    assert _result(CallerControlledResolver(), handle)["candidate_vector_calculated_complete"] is True


def test_key_exposure_and_cross_store_replay_attacks_are_reproducible():
    first, first_handle = _store()
    second, second_handle = _store()
    assert getattr(first, "_TrustedInMemoryManifestStore__trust_root") == TRUST_ROOT
    assert first_handle == second_handle
    assert second.resolve(first_handle).immutable_handle == first_handle


def test_payload_row_provenance_gap_is_reproducible():
    rows = _rows()
    rows[0]["value"] = "9999"
    store, handle = _store(rows, payload=b"unrelated bytes with no extracted numeric value")
    assert _result(store, handle)["ordered_features"]["credit_spreads"]["candidate_value"] == 999900.0


def test_self_governed_policy_and_revision_chronology_attacks_are_reproducible():
    rules = _rules(maximum_staleness=1_000_000)
    for rule in rules.values():
        rule["maximum_staleness_days"] = 1_000_000
    store, handle = _store(rules=rules)
    assert _result(store, handle, "2030-01-31")["features_calculated"] == 4

    revisions = _revisions()
    revisions["INDPRO"].update(coverage_start="2021-01-01", coverage_end="2019-01-01")
    store, handle = _store(revisions=revisions)
    assert _result(store, handle)["features_calculated"] == 4


def test_row_and_payload_retrieval_chronology_gap_is_reproducible():
    rows = _rows()
    for row in rows:
        row["retrieved_on"] = "2020-01-31"
    store, handle = _store(rows)
    assert _result(store, handle)["features_calculated"] == 4


def test_canonical_mutation_fails_before_semantic_validation():
    payload = _payload()
    payload["verdict"]["v7_accepted_as_trusted_results_blind_feature_foundation"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v7_feature_review(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p["bindings"]["pit_v7_foundation"].update(role="accepted_foundation"), "bindings differs"),
        (lambda p: p["review_boundary"].update(real_predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["exact_bundle_closure"].update(review_closure_changes_v7_acceptance=True), "bundle closure differs"),
        (lambda p: p["verdict"].update(v7_accepted_as_trusted_results_blind_feature_foundation=True), "rejection verdict differs"),
        (lambda p: p["synthetic_attack_evidence"].update(direct_global_trusted_resolver_registry_injection="rejected"), "attack evidence differs"),
        (lambda p: p["findings"]["P1"][0].update(finding="trust_is_secure"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(required_remediation="none"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][2].update(evidence="payload_provenance_proven"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(severity="P2"), "P1 finding semantics differ"),
        (lambda p: p["findings"]["P1"][4].update(finding_id="P1_revision_resolved"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P2"][0].update(required_remediation="none"), "P2 finding content differs"),
        (lambda p: p["findings"]["P2"][1].update(finding="package_closed"), "P2 finding content differs"),
        (lambda p: p["required_successor_gates"].update(process_owned_non_caller_mutable_resolver_and_trust_anchor="complete"), "successor gates differ"),
        (lambda p: p["required_successor_gates"].pop("payload_to_row_and_governed_object_provenance"), "successor gates differ"),
        (lambda p: p["preserved_authorities"].update(predictor_value_access_authorized=True), "authorities differs"),
        (lambda p: p["preserved_authorities"].update(trades_authorized=0), "authorities differs"),
        (lambda p: p["verification"].update(real_values_or_external_endpoints_used=True), "verification differs"),
    ],
)
def test_semantic_mutations_cannot_weaken_review(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_all_authorities_and_successor_gates_remain_closed():
    payload = _payload()
    assert payload["preserved_authorities"] == review.EXPECTED_AUTHORITIES
    assert all(value is False for value in review.EXPECTED_AUTHORITIES.values())
    assert set(payload["required_successor_gates"]) == review.REQUIRED_GATES
    assert all(value == "required_unmet" for value in payload["required_successor_gates"].values())


def test_all_findings_are_present_in_ranked_order():
    payload = _payload()
    for severity, expected in review.EXPECTED_FINDING_IDS.items():
        assert [item["finding_id"] for item in payload["findings"][severity]] == expected
