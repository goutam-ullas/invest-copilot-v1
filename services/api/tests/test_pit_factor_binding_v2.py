"""Adversarial tests for the sealed-market no-results factor binding v2."""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from app.fund_policy.pit_factor_binding_v2 import (
    DEFAULT_BINDING_PATH,
    DEFAULT_PREDECESSOR_BINDING_PATH,
    DEFAULT_STATUS_PATH,
    EXPECTED_BINDING_CANONICAL_SHA256,
    EXPECTED_FACTORS,
    MARKET_DATASET_HASH,
    MARKET_FACTORS,
    MARKET_MANIFEST_HASH,
    MARKET_MANIFEST_KEY,
    MARKET_PACKAGE_FILE_SHA256,
    MARKET_PACKAGE_REPOSITORY_PATH,
    MARKET_PROVENANCE_CANONICAL_SHA256,
    MARKET_PROVENANCE_FILE_SHA256,
    MARKET_PROVENANCE_REPOSITORY_PATH,
    MARKET_ROW_COUNT,
    PREDECESSOR_CANONICAL_SHA256,
    PREDECESSOR_CONTRACT_REPOSITORY_PATH,
    PREDECESSOR_FILE_SHA256,
    REPO_ROOT,
    canonical_hash,
    validate_binding_contract,
    validate_status_artifact,
)


def _binding():
    return json.loads(DEFAULT_BINDING_PATH.read_text(encoding="utf-8"))


def _status():
    return json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))


def _factor(payload, factor_id):
    return next(item for item in payload["factors"] if item["factor_id"] == factor_id)


def _manifest(payload, manifest_key):
    return next(
        item for item in payload["source_manifests"]
        if item["manifest_key"] == manifest_key
    )


def test_repository_v2_contract_and_status_validate_without_results():
    binding = _binding()
    result = validate_binding_contract(binding, verify_repository_artifacts=False)
    status_result = validate_status_artifact(_status())

    assert result["valid"] is True
    assert result["content_hash"] == EXPECTED_BINDING_CANONICAL_SHA256
    assert result["market_manifest_hash"] == MARKET_MANIFEST_HASH
    assert result["factor_count"] == result["blocked_factor_count"] == 11
    assert result["final_complete"] is False
    assert status_result["valid"] is True
    assert status_result["blocked_factor_count"] == 11
    assert set(item["factor_id"] for item in binding["factors"]) == EXPECTED_FACTORS
    assert all(item["admissibility_status"].startswith("blocked_") for item in binding["factors"])
    assert binding["status"] == {
        "factor_count": 11,
        "admissible_factor_count": 0,
        "blocked_factor_count": 11,
        "final_complete": False,
        "calibration_input_emitted": False,
        "database_write_performed": False,
    }


def test_exact_market_seal_and_provenance_metadata_are_bound_structurally():
    market = _manifest(_binding(), MARKET_MANIFEST_KEY)
    assert market["manifest_hash"] == MARKET_MANIFEST_HASH
    assert market["dataset_hash"] == MARKET_DATASET_HASH
    assert market["package_file_sha256"] == MARKET_PACKAGE_FILE_SHA256
    assert market["row_count"] == MARKET_ROW_COUNT
    assert market["status"] == "sealed_research_proxy_zero_authority"
    assert market["historical_pit_authority"] is False
    assert market["retrieval_provenance_canonical_sha256"] == MARKET_PROVENANCE_CANONICAL_SHA256
    assert market["provider_retrieval_dependent"] is True
    assert market["provider_repeatability_claimed"] is False



def test_local_evidence_presence_integration_when_explicitly_enabled():
    if os.environ.get("FUND_RUN_LOCAL_EVIDENCE_TESTS") != "1":
        pytest.skip("set FUND_RUN_LOCAL_EVIDENCE_TESTS=1 for local evidence verification")
    package_path = REPO_ROOT / MARKET_PACKAGE_REPOSITORY_PATH
    provenance_path = REPO_ROOT / MARKET_PROVENANCE_REPOSITORY_PATH
    if not package_path.is_file() or not provenance_path.is_file():
        pytest.fail("explicit local evidence verification requires the exact package and provenance")

    result = validate_binding_contract(_binding(), artifact_root=REPO_ROOT)
    assert result["valid"] is True
    assert hashlib.sha256(package_path.read_bytes()).hexdigest() == MARKET_PACKAGE_FILE_SHA256
    assert hashlib.sha256(provenance_path.read_bytes()).hexdigest() == MARKET_PROVENANCE_FILE_SHA256


def test_missing_package_fails_closed_with_configurable_artifact_root(tmp_path):
    with pytest.raises(ValueError, match="package file is missing or hash-mismatched"):
        validate_binding_contract(_binding(), artifact_root=tmp_path)


def test_ambiguous_artifact_location_configuration_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="either artifact_root or artifact_resolver"):
        validate_binding_contract(
            _binding(),
            artifact_root=tmp_path,
            artifact_resolver=lambda repository_path: tmp_path / repository_path,
        )


def test_market_sources_use_only_immutable_snapshot_rows_and_exact_manifest_key():
    binding = _binding()
    market = _manifest(binding, MARKET_MANIFEST_KEY)
    referenced_factors = set()
    referenced_series = set()
    for factor in binding["factors"]:
        for source in factor["source_series"]:
            assert source["table"] != "market_price_daily"
            assert source["manifest_key"] != "market_total_return_vintage_pending"
            if source["manifest_key"] == MARKET_MANIFEST_KEY:
                assert source["table"] == "fund_market_price_snapshot_rows"
                assert source["source_id"] == "yfinance"
                referenced_factors.add(factor["factor_id"])
                referenced_series.add(source["series_id"])
    assert referenced_factors == MARKET_FACTORS == set(market["factor_ids"])
    assert referenced_series == {"SPY", "USO", "XLK"} == set(market["series_ids"])


def test_only_closed_market_blockers_were_removed():
    binding = _binding()
    expected_proxy_blocker = {
        "energy_commodities": "uso_proxy_not_governance_accepted",
        "global_equity": "spy_global_proxy_not_governance_accepted",
        "technology_equity": "xlk_technology_proxy_not_governance_accepted",
        "technology_relative_equity": "xlk_and_spy_proxy_pair_not_governance_accepted",
    }
    for factor_id in MARKET_FACTORS:
        factor = _factor(binding, factor_id)
        blockers = set(factor["blockers"])
        assert "market_total_return_manifest_hash_pending" not in blockers
        assert "market_provider_precedence_not_sealed" not in blockers
        assert expected_proxy_blocker[factor_id] in blockers
        assert "historical_as_known_lineage_absent" in blockers
        assert "binding_not_integrated_into_a_new_preregistration_version" in blockers
        assert any("provider_retrieval_dependent" in item for item in factor["semantic_proxy_caveats"])
        assert "historical_pit_authority_is_false" in factor["lag_pit_rule"]
    assert "two_leg_horizon_operator_not_implemented" in _factor(
        binding, "technology_relative_equity"
    )["blockers"]


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("manifest_hash", "0" * 64),
        ("dataset_hash", "0" * 64),
        ("package_file_sha256", "0" * 64),
        ("row_count", 20_490),
        ("status", "sealed"),
        ("historical_pit_authority", True),
        ("provider_retrieval_dependent", False),
        ("retrieval_provenance_canonical_sha256", "0" * 64),
    ],
)
def test_market_seal_metadata_mutations_fail(field, replacement):
    binding = _binding()
    _manifest(binding, MARKET_MANIFEST_KEY)[field] = replacement
    with pytest.raises(ValueError, match="market metadata|manifest metadata"):
        validate_binding_contract(binding, verify_repository_artifacts=False)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda manifest: manifest["series_ids"].remove("SPY"),
        lambda manifest: manifest["factor_ids"].remove("global_equity"),
        lambda manifest: manifest["supporting_hashes"].pop(),
    ],
)
def test_market_manifest_association_mutations_fail(mutation):
    binding = _binding()
    mutation(_manifest(binding, MARKET_MANIFEST_KEY))
    with pytest.raises(ValueError, match="manifest association"):
        validate_binding_contract(binding, verify_repository_artifacts=False)


def test_market_source_reference_and_factor_text_mutations_fail():
    binding = _binding()
    source = _factor(binding, "global_equity")["source_series"][0]
    source["table"] = "market_price_daily"
    with pytest.raises(ValueError, match="immutable snapshot storage"):
        validate_binding_contract(binding, verify_repository_artifacts=False)

    binding = _binding()
    _factor(binding, "growth")["transformation"] += "_mutated"
    with pytest.raises(ValueError, match="reviewed v2 canonical contract hash"):
        validate_binding_contract(binding, verify_repository_artifacts=False)

    binding = _binding()
    _factor(binding, "global_equity")["blockers"].remove("historical_as_known_lineage_absent")
    with pytest.raises(ValueError, match="historical as-known blocker"):
        validate_binding_contract(binding, verify_repository_artifacts=False)


@pytest.mark.parametrize("field", ["authority", "scenario_outcomes", "empirical_outcomes", "results"])
def test_authority_and_outcome_fields_are_forbidden(field):
    binding = _binding()
    _factor(binding, "global_equity")[field] = False
    with pytest.raises(ValueError, match="results or authority"):
        validate_binding_contract(binding, verify_repository_artifacts=False)


def test_admission_activity_and_prereg_v3_claims_fail_closed():
    binding = _binding()
    _factor(binding, "global_equity")["admissibility_status"] = "admissible"
    with pytest.raises(ValueError, match="cannot claim admission"):
        validate_binding_contract(binding, verify_repository_artifacts=False)

    binding = _binding()
    binding["status"]["calibration_input_emitted"] = True
    with pytest.raises(ValueError, match="overstates completion or activity"):
        validate_binding_contract(binding, verify_repository_artifacts=False)

    status = _status()
    status["controls"]["preregistration_v3_produced"] = True
    with pytest.raises(ValueError, match="overstate"):
        validate_status_artifact(status)


def test_status_binds_exact_v2_bytes_and_canonical_content():
    status = _status()
    record = status["binding_contract"]
    assert record["file_sha256"] == hashlib.sha256(DEFAULT_BINDING_PATH.read_bytes()).hexdigest()
    assert record["canonical_content_sha256"] == canonical_hash(_binding())
    assert record["canonical_content_sha256"] == EXPECTED_BINDING_CANONICAL_SHA256


def test_status_binds_exact_v1_predecessor_bytes_and_canonical_content():
    predecessor = _status()["predecessor_binding"]
    predecessor_payload = json.loads(
        DEFAULT_PREDECESSOR_BINDING_PATH.read_text(encoding="utf-8")
    )
    assert predecessor == {
        "path": PREDECESSOR_CONTRACT_REPOSITORY_PATH,
        "file_sha256": PREDECESSOR_FILE_SHA256,
        "canonical_content_sha256": PREDECESSOR_CANONICAL_SHA256,
    }
    assert hashlib.sha256(
        DEFAULT_PREDECESSOR_BINDING_PATH.read_bytes()
    ).hexdigest() == PREDECESSOR_FILE_SHA256
    assert canonical_hash(predecessor_payload) == PREDECESSOR_CANONICAL_SHA256


@pytest.mark.parametrize("field", ["path", "file_sha256", "canonical_content_sha256"])
def test_predecessor_binding_mutations_fail(field):
    status = _status()
    status["predecessor_binding"][field] = "0" * 64
    with pytest.raises(ValueError, match="predecessor binding differs"):
        validate_status_artifact(status)
