"""Adversarial tests for the strict no-results eleven-factor binding."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.pit_factor_binding import (
    DEFAULT_BINDING_PATH,
    DEFAULT_STATUS_PATH,
    ECB_MANIFEST_HASH,
    EXPECTED_BINDING_CANONICAL_SHA256,
    EXPECTED_FACTORS,
    FRED_MANIFEST_HASH,
    canonical_hash,
    validate_binding_contract,
    validate_status_artifact,
)


def _binding():
    return json.loads(DEFAULT_BINDING_PATH.read_text(encoding="utf-8"))


def _factor(payload, factor_id):
    return next(item for item in payload["factors"] if item["factor_id"] == factor_id)


def _manifest(payload, manifest_key):
    return next(
        item for item in payload["source_manifests"]
        if item["manifest_key"] == manifest_key
    )


def test_repository_contract_and_status_are_strict_no_results_artifacts():
    binding = _binding()
    validation = validate_binding_contract(binding)
    status = json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))
    status_validation = validate_status_artifact(status)

    assert validation["valid"] is True
    assert validation["factor_count"] == validation["blocked_factor_count"] == 11
    assert validation["final_complete"] is False
    assert status_validation["valid"] is True
    assert set(item["factor_id"] for item in binding["factors"]) == EXPECTED_FACTORS
    assert all(item["admissibility_status"].startswith("blocked_") for item in binding["factors"])
    assert all(item["silent_proxy_substitution_permitted"] is False for item in binding["factors"])


def test_exact_sealed_and_pending_manifest_bindings_are_preserved():
    binding = _binding()
    fred = _manifest(binding, "fred_normalized_vintage_2026_08_06")
    ecb = _manifest(binding, "ecb_normalized_vintage_2026_08_06")
    market = _manifest(binding, "market_total_return_vintage_pending")

    assert fred["manifest_hash"] == FRED_MANIFEST_HASH
    assert ecb["manifest_hash"] == ECB_MANIFEST_HASH
    assert ecb["factor_ids"] == []
    assert market["manifest_hash"] is None
    assert market["status"] == "pending_immutable_manifest"
    assert binding["global_rules"]["raw_provider_payloads_retained"] is False


def test_status_binds_exact_contract_bytes_and_canonical_content():
    status = json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))
    record = status["binding_contract"]
    assert record["file_sha256"] == hashlib.sha256(DEFAULT_BINDING_PATH.read_bytes()).hexdigest()
    assert record["canonical_content_sha256"] == canonical_hash(_binding())
    assert record["canonical_content_sha256"] == EXPECTED_BINDING_CANONICAL_SHA256


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        (
            "transformation",
            "yoy_growth_t=100*(INDPRO_t/INDPRO_t_minus_12-1);prepared_level_t=yoy_growth_t",
        ),
        ("horizon_aggregation", "acceleration_change_h=sum_of_monthly_accelerations"),
    ],
)
def test_growth_formula_and_horizon_text_are_exactly_hash_bound(field, replacement):
    binding = _binding()
    _factor(binding, "growth")[field] = replacement
    with pytest.raises(ValueError, match="reviewed canonical contract hash"):
        validate_binding_contract(binding)


@pytest.mark.parametrize(
    "field",
    [
        "raw_series_kind",
        "prepared_series_kind",
        "monthly_timestamp_rule",
        "transformation",
        "horizon_aggregation",
        "lag_pit_rule",
        "semantic_proxy_caveats",
        "blockers",
        "admissibility_status",
    ],
)
def test_any_factor_text_mutation_fails_canonical_binding(field):
    binding = _binding()
    factor = _factor(binding, "ten_year_yield")
    if isinstance(factor[field], list):
        factor[field].append("mutated binding text")
    else:
        factor[field] = f"{factor[field]}_mutated"

    with pytest.raises(ValueError, match="reviewed canonical contract hash"):
        validate_binding_contract(binding)


@pytest.mark.parametrize(
    ("field", "mutation"),
    [
        ("status", lambda value: "sealed"),
        ("series_ids", lambda value: [item for item in value if item != "INDPRO"]),
        ("factor_ids", lambda value: [item for item in value if item != "growth"]),
    ],
)
def test_fred_status_and_associations_are_exactly_bound(field, mutation):
    binding = _binding()
    fred = _manifest(binding, "fred_normalized_vintage_2026_08_06")
    fred[field] = mutation(fred[field])
    with pytest.raises(ValueError, match="source manifest metadata|source manifest association"):
        validate_binding_contract(binding)


@pytest.mark.parametrize(
    "field",
    ["authority", "scenario_outcomes", "empirical_outcomes", "calibration_estimates"],
)
def test_results_and_authority_fields_are_forbidden_at_any_depth(field):
    binding = _binding()
    _factor(binding, "growth")[field] = []
    with pytest.raises(ValueError, match="results or authority"):
        validate_binding_contract(binding)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(extra_field=True),
        lambda value: value["global_rules"].update(extra_field=True),
        lambda value: value["source_manifests"][0].update(extra_field=True),
        lambda value: value["factors"][0].update(extra_field=True),
        lambda value: value["factors"][0]["source_series"][0].update(extra_field=True),
        lambda value: value["status"].update(extra_field=True),
    ],
)
def test_unknown_fields_fail_closed_at_every_contract_layer(mutate):
    binding = _binding()
    mutate(binding)
    with pytest.raises(ValueError, match="unknown or missing fields"):
        validate_binding_contract(binding)


def test_silent_proxy_substitution_and_proxy_permission_fail_closed():
    binding = _binding()
    credit = _factor(binding, "credit_spreads")
    credit["source_series"][0]["series_id"] = "BAMLH0A0HYM2"
    with pytest.raises(ValueError, match="silently substitutes"):
        validate_binding_contract(binding)

    binding = _binding()
    _factor(binding, "growth")["silent_proxy_substitution_permitted"] = True
    with pytest.raises(ValueError, match="silent proxy substitution"):
        validate_binding_contract(binding)


def test_market_manifest_cannot_be_invented_or_market_blockers_removed():
    binding = _binding()
    _manifest(binding, "market_total_return_vintage_pending")["manifest_hash"] = "0" * 64
    with pytest.raises(
        ValueError,
        match="source manifest metadata differs|market manifest must remain pending",
    ):
        validate_binding_contract(binding)

    binding = _binding()
    _factor(binding, "global_equity")["blockers"].remove(
        "market_total_return_manifest_hash_pending"
    )
    with pytest.raises(ValueError, match="must remain blocked pending"):
        validate_binding_contract(binding)


@pytest.mark.parametrize("factor_id", ["fiscal_stress", "market_liquidity"])
def test_explicitly_unavailable_factors_cannot_claim_admission(factor_id):
    binding = _binding()
    _factor(binding, factor_id)["admissibility_status"] = "admissible"
    with pytest.raises(ValueError, match="cannot claim admission|must remain explicitly blocked"):
        validate_binding_contract(binding)


def test_technology_relative_horizon_semantics_cannot_be_collapsed():
    binding = _binding()
    relative = _factor(binding, "technology_relative_equity")
    relative["horizon_aggregation"] = "compound_monthly_XLK_minus_SPY_active_returns"
    with pytest.raises(ValueError, match="technology relative horizon semantics"):
        validate_binding_contract(binding)

    binding = _binding()
    relative = _factor(binding, "technology_relative_equity")
    relative["transformation"] = "monthly_active_return=XLK_return-SPY_return"
    with pytest.raises(ValueError, match="technology relative monthly semantics"):
        validate_binding_contract(binding)


def test_final_complete_claim_and_activity_claims_fail_while_any_factor_is_blocked():
    binding = _binding()
    binding["status"]["final_complete"] = True
    with pytest.raises(ValueError, match="overstates completion|final-complete"):
        validate_binding_contract(binding)

    binding = _binding()
    binding["status"]["calibration_input_emitted"] = True
    with pytest.raises(ValueError, match="overstates completion or activity"):
        validate_binding_contract(binding)


def test_factor_removal_duplication_and_semantic_relabelling_fail_closed():
    binding = _binding()
    binding["factors"].pop()
    with pytest.raises(ValueError, match="eleven factor"):
        validate_binding_contract(binding)

    binding = _binding()
    binding["factors"][-1] = copy.deepcopy(binding["factors"][0])
    with pytest.raises(ValueError, match="unique"):
        validate_binding_contract(binding)

    binding = _binding()
    _factor(binding, "inflation")["unit"] = "decimal_return"
    with pytest.raises(ValueError, match="semantics differ"):
        validate_binding_contract(binding)


def test_status_artifact_cannot_overstate_or_hide_blockers(tmp_path: Path):
    status = json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))
    status["summary"]["final_complete"] = True
    with pytest.raises(ValueError, match="overstates completion"):
        validate_status_artifact(status)

    status = json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))
    status["blocked_factors"].remove("fiscal_stress")
    with pytest.raises(ValueError, match="enumerate every blocked factor"):
        validate_status_artifact(status)

    status = json.loads(DEFAULT_STATUS_PATH.read_text(encoding="utf-8"))
    status["binding_contract"]["file_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="file hash mismatch"):
        validate_status_artifact(status)
