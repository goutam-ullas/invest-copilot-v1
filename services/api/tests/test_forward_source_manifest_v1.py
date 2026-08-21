from copy import deepcopy

import pytest

from app.fund_policy.forward_source_manifest_v1 import (
    build_source_manifest,
    validate_source_manifest,
)


def test_manifest_is_valid_and_value_blind():
    manifest = build_source_manifest()
    validate_source_manifest(manifest)
    assert manifest["status"] == "VALUE_BLIND_MANIFEST_NO_NUMERIC_SOURCE_READ"


def test_us_only_fundamentals_cannot_pose_as_global():
    manifest = build_source_manifest()
    manifest["sources"]["global_equity_fundamentals"]["prohibited"].remove(
        "represent_US_only_as_global"
    )
    with pytest.raises(ValueError, match="US-only masquerade"):
        validate_source_manifest(manifest)


def test_equity_coverage_gates_fail_closed():
    manifest = build_source_manifest()
    manifest["sources"]["global_equity_fundamentals"]["coverage_gate"][
        "minimum_portfolio_weight_with_core_fields"
    ] = .7
    with pytest.raises(ValueError, match="coverage gate"):
        validate_source_manifest(manifest)


def test_buybacks_and_growth_remain_declared_priors_on_aggregate_path():
    manifest = build_source_manifest()
    manifest["sources"]["global_equity_fundamentals"]["aggregate_metric_path"][
        "prior_based_fields"
    ] = []
    with pytest.raises(ValueError, match="prior-based fields"):
        validate_source_manifest(manifest)


def test_linker_yield_definition_cannot_be_assumed():
    manifest = build_source_manifest()
    manifest["sources"]["inflation_linked_bond_fund_metrics"]["required_fields"].remove(
        "real_yield_definition"
    )
    with pytest.raises(ValueError, match="real-yield definition"):
        validate_source_manifest(manifest)


@pytest.mark.parametrize("authority", [
    "numeric_source_read", "network_acquisition", "database_query", "model_fitting",
    "selection", "allocation", "deployment", "orders", "trades",
])
def test_manifest_rejects_expanded_authority(authority):
    manifest = deepcopy(build_source_manifest())
    manifest["authority"][authority] = True
    with pytest.raises(ValueError, match="authority expanded"):
        validate_source_manifest(manifest)
