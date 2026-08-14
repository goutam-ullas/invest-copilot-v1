from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal

import pytest

from app.fund_policy import pit_v6_feature_adapter as adapter
from app.fund_policy import pit_v6_feature_review as review


REGISTRY = "1" * 64
MANIFEST = "2" * 64
ARCHIVE = "3" * 64
PAYLOAD = "4" * 64
ORIGIN = "2020-01-31"


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="utf-8"))


def _row(series, observed, available, value, revision="r1", retrieved="2020-03-01T00:00:00Z"):
    return {
        "research_profile_id": adapter.RESEARCH_PROFILE_ID,
        "source_registry_hash": REGISTRY,
        "source_id": "fred_alfred",
        "series_id": series,
        "observation_date": observed,
        "available_at": available,
        "retrieved_at": retrieved,
        "release_id": "release-1",
        "revision_id": revision,
        "value": value,
        "source_payload_hash": PAYLOAD,
    }


def _monthly(series, base):
    return [
        _row(series, "2018-12-01", "2018-12-20T15:00:00Z", base),
        _row(series, "2019-01-01", "2019-01-20T15:00:00Z", base + 1),
        _row(series, "2019-12-01", "2019-12-20T15:00:00Z", base + 12),
        _row(series, "2020-01-01", "2020-01-20T15:00:00Z", base + 14),
    ]


def _rows(credit=None):
    return [
        credit or _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T22:00:00Z", "4"),
        *_monthly("INDPRO", Decimal("100")),
        *_monthly("CPIAUCSL", 200),
        _row("DGS10", "2020-01-30", "2020-01-30T22:00:00Z", "2"),
        _row("T10YIE", "2020-01-30", "2020-01-30T22:00:00Z", "1.5"),
    ]


def _seal(rows, **kwargs):
    return adapter.seal_synthetic_descriptor(
        rows,
        source_registry_hash=REGISTRY,
        manifest_hash=kwargs.pop("manifest_hash", MANIFEST),
        archive_file_sha256=kwargs.pop("archive_file_sha256", ARCHIVE),
        **kwargs,
    )


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(review, "CANONICAL_SHA256", review.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        review.validate_pit_v6_feature_review(payload)


def test_repository_review_validates_and_rejects_v6_foundation():
    assert review.load_and_validate_pit_v6_feature_review() == {
        "valid": True,
        "verdict": "v6_rejected_as_results_blind_feature_foundation",
        "P0_findings": 2,
        "P1_findings": 7,
        "P2_findings": 2,
        "successor_gates_unmet": 10,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def test_all_exact_bundle_and_upstream_bindings_match_bytes():
    assert len(review.EXPECTED_BINDINGS) == 11
    for binding in review.EXPECTED_BINDINGS.values():
        path = review.REPO_ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_review_is_additive_and_v6_files_are_unchanged():
    payload = _payload()
    assert payload["additive_review_only"] is True
    for name in ("pit_v6_contract", "pit_v6_adapter", "pit_v6_tests"):
        binding = payload["bindings"][name]
        assert hashlib.sha256((review.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]


def test_synthetic_self_asserted_lineage_and_seal_chronology_attacks_are_reproducible():
    rows = _rows()
    descriptor = _seal(rows, manifest_hash="a" * 64, archive_file_sha256="b" * 64, sealed_at_date="1900-01-01")
    assert adapter.validate_sealed_descriptor(descriptor, rows)


def test_synthetic_timezone_rollback_attack_is_reproducible():
    credit = _row(
        "BAMLH0A0HYM2",
        "2020-01-31",
        "2020-02-01T00:30:00+14:00",
        "7",
        retrieved="2020-02-02T00:30:00+14:00",
    )
    rows = _rows(credit)
    result = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 700.0


def test_synthetic_revision_precedence_attack_is_reproducible():
    rows = _rows()
    rows[0] = _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T22:00:00Z", "4", revision="r9")
    rows.insert(1, _row("BAMLH0A0HYM2", "2020-01-30", "2020-01-30T22:00:00Z", "9", revision="r10"))
    result = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_value"] == 400.0


def test_synthetic_decimal_exponent_and_staleness_attacks_are_reproducible():
    _, rendered = adapter.canonical_number(Decimal("1E-100000"))
    assert len(rendered) == 100002
    stale = _row(
        "BAMLH0A0HYM2", "1900-01-01", "1900-01-02T00:00:00Z", "6",
        retrieved="1900-01-03T00:00:00Z",
    )
    rows = _rows(stale)
    result = adapter.construct_sealed_forecast_features(_seal(rows), rows, origin=ORIGIN)
    assert result["ordered_features"]["credit_spreads"]["candidate_calculated"] is True
    assert result["ordered_features"]["credit_spreads"]["observation_dates"] == ["1900-01-01"]
    assert result["features_admitted"] == 0


def test_canonical_mutation_fails_before_semantic_validation():
    payload = _payload()
    payload["verdict"]["v6_accepted_as_results_blind_feature_foundation"] = True
    with pytest.raises(ValueError, match="canonical content"):
        review.validate_pit_v6_feature_review(payload)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["feature_contract"]["formulas"].update(growth="use_t_plus_12_outcome"),
        lambda p: p["forecast_origin_contract"].update(selection="choose_earliest_revision"),
        lambda p: p["sealed_dataset_descriptor_contract"].update(hash_rule="none"),
        lambda p: p["row_contract"].update(numeric_policy="accept_nan_and_boolean"),
        lambda p: p.update(results_blind_boundary={}),
        lambda p: p.update(authority={"adapter_candidate_complete": True}),
        lambda p: p["revision_admission"].update(feature_admission_rule="ignore_revision_completeness"),
        lambda p: p.update(purpose="production_trading_adapter"),
    ],
)
def test_v6_semantic_weakening_attacks_are_reproducible_after_rebinding(monkeypatch, mutate):
    payload = json.loads(adapter.DEFAULT_PATH.read_text(encoding="utf-8"))
    mutate(payload)
    monkeypatch.setattr(adapter, "CANONICAL_SHA256", adapter.canonical_hash(payload))
    assert adapter.validate_pit_v6_contract(payload)["valid"] is True


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda p: p.update(additive_review_only=1), "identity differs"),
        (lambda p: p["bindings"]["pit_v6_adapter"].update(role="accepted_adapter"), "bindings differs"),
        (lambda p: p["review_boundary"].update(real_predictor_values_accessed=True), "review boundary differs"),
        (lambda p: p["exact_bundle_closure"].update(review_closure_changes_v6_acceptance=True), "bundle closure differs"),
        (lambda p: p["verdict"].update(v6_accepted_as_results_blind_feature_foundation=True), "rejection verdict differs"),
        (lambda p: p["synthetic_attack_evidence"].update(all_semantic_mutations_above_passed_v6_validator=False), "attack evidence differs"),
        (lambda p: p["synthetic_attack_evidence"]["semantic_mutations_after_canonical_rebinding"].pop(), "attack evidence differs"),
        (lambda p: p["synthetic_attack_evidence"].update(caller_invented_manifest_archive_and_payload_hashes="rejected"), "attack evidence differs"),
        (lambda p: p["findings"]["P0"][0].update(severity="P1"), "P0 finding semantics differ"),
        (lambda p: p["findings"]["P0"][0].update(finding="lineage authenticated"), "P0 finding content differs"),
        (lambda p: p["findings"]["P0"][1].update(required_remediation="none"), "P0 finding content differs"),
        (lambda p: p["findings"]["P1"][0].update(evidence="timezone safe"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][1].update(finding_id="P1_revision_resolved"), "P1 finding registry differs"),
        (lambda p: p["findings"]["P1"][2].update(required_remediation="none"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][3].update(finding="validator complete"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][4].update(evidence="bounded"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][5].update(finding="complete"), "P1 finding content differs"),
        (lambda p: p["findings"]["P1"][6].update(required_remediation="admit stale data"), "P1 finding content differs"),
        (lambda p: p["findings"]["P2"][0].update(finding="manifest connected"), "P2 finding content differs"),
        (lambda p: p["findings"]["P2"][1].update(evidence="uniform"), "P2 finding content differs"),
        (lambda p: p["required_successor_gates"].update(trusted_manifest_resolution_and_descriptor_authentication="complete"), "successor gates differ"),
        (lambda p: p["required_successor_gates"].pop("source_specific_staleness_and_joint_coverage"), "successor gates differ"),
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
