from copy import deepcopy

import pytest

from app.fund_policy.external_cma_ensemble_v1 import summarize_reference_set, validate_observations, validate_source_content


def row(provider="a", source_asset="World", sleeve="global_equity", value=.05, low=10, high=10):
    return {
        "provider": provider, "as_of_date": "2025-12-31",
        "horizon_years_min": low, "horizon_years_max": high,
        "source_asset": source_asset, "target_sleeve": sleeve,
        "mapping_grade": "CLOSE_ASSET_CLASS_PROXY", "mapping_notes": "proxy mapping",
        "hedge_convention": "unhedged", "return_value": value,
        "return_type": "annualized_geometric_total_return", "currency": "EUR",
        "inflation_convention": "nominal", "provider_fee_basis": "provider basis",
        "fund_overlay": "pending", "tax_convention": "pre_owner_tax_overlay",
        "source_locator": "p1", "source_id": provider, "source_sha256": "a" * 64,
        "direct_or_derived": "DIRECT_SOURCE_CELL",
    }


def test_mixed_targets_are_not_called_an_ensemble():
    summary = summarize_reference_set([
        row("a", "World", low=10, high=15),
        row("b", "AC World", value=.07, low=10, high=10),
    ])
    assert summary["global_equity"]["claim_label"] == "MIXED_HORIZON_REFERENCE_SPAN_NOT_ENSEMBLE"
    assert "median" not in summary["global_equity"]


def test_derived_observation_fails_closed():
    candidate = row()
    candidate["direct_or_derived"] = "DERIVED"
    with pytest.raises(ValueError, match="derived"):
        validate_observations([candidate])


def test_missing_mapping_semantics_fail_closed():
    candidate = row()
    candidate["hedge_convention"] = ""
    with pytest.raises(ValueError, match="incomplete"):
        validate_observations([candidate])


def test_empty_source_locator_fails_closed():
    candidate = row()
    candidate["source_locator"] = ""
    with pytest.raises(ValueError, match="incomplete"):
        validate_observations([candidate])


def test_source_hash_drift_fails_closed():
    content = b"%PDF-1.7\nsource"
    with pytest.raises(ValueError, match="hash changed"):
        validate_source_content(content, "0" * 64)


def test_invalid_horizon_fails_closed():
    candidate = deepcopy(row())
    candidate["horizon_years_min"] = 15
    candidate["horizon_years_max"] = 10
    with pytest.raises(ValueError, match="horizon"):
        validate_observations([candidate])
