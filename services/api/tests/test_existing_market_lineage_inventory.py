"""Adversarial tests for the existing-data-first market-lineage inventory."""

from __future__ import annotations

import json

import pytest

from app.fund_policy.existing_market_lineage_inventory import (
    DEFAULT_CORRECTION_PATH,
    DEFAULT_FINDING_ID_CORRECTION_PATH,
    DEFAULT_INVENTORY_PATH,
    validate_existing_market_lineage_correction,
    validate_existing_market_lineage_finding_id_correction,
    validate_existing_market_lineage_inventory,
)


def _inventory():
    return json.loads(DEFAULT_INVENTORY_PATH.read_text(encoding="utf-8"))


def _correction():
    return json.loads(DEFAULT_CORRECTION_PATH.read_text(encoding="utf-8"))


def _finding_id_correction():
    return json.loads(DEFAULT_FINDING_ID_CORRECTION_PATH.read_text(encoding="utf-8"))


def test_repository_inventory_preserves_asymmetric_disposition():
    assert validate_existing_market_lineage_inventory(_inventory()) == {
        "valid": True,
        "exact_outcome_series_available": 6,
        "new_outcome_fetch_required": False,
        "strict_market_inputs_resolved": False,
        "vendor_procurement_authorized": False,
        "calibration_run_authorized": False,
    }


@pytest.mark.parametrize("field", [
    "external_market_provider_calls", "new_market_data_downloaded", "database_rows_written",
    "empirical_scenario_outcomes_inspected", "account_results_inspected", "private_holdings_queried",
])
def test_inventory_cannot_claim_prohibited_access(field):
    payload = _inventory()
    payload["inventory_method"][field] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)


def test_current_vintage_proxy_cannot_be_promoted_to_pit():
    payload = _inventory()
    payload["database_inventory"]["fund_market_price_snapshot_rows"]["historical_pit_authority"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)


def test_polygon_short_history_and_sharadar_absence_cannot_be_overstated():
    payload = _inventory()
    payload["database_inventory"]["pit_price_daily"]["minimum_120_month_history_met"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)
    payload = _inventory()
    payload["database_inventory"]["sharadar_sep"]["target_etf_rows"]["SPY"] = 1
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)


def test_outcome_availability_does_not_grant_admission_or_input_use():
    payload = _inventory()
    payload["exact_owner_instrument_outcome_inventory"]["outcome_admission_currently_granted"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)
    payload = _inventory()
    payload["exact_owner_instrument_outcome_inventory"]["required_before_use"].remove(
        "do_not_use_as_historical_market_state_inputs"
    )
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)


@pytest.mark.parametrize("field", [
    "external_market_data_fetch_authorized", "historical_outcome_access_authorized",
    "calibration_run_authorized", "factor_admission_authorized", "capital_deployment_authorized",
    "orders_authorized", "trades_authorized",
])
def test_inventory_cannot_grant_authority(field):
    payload = _inventory()
    payload["authority"][field] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_inventory(payload)


def test_correction_closes_only_the_source_subtotal_typo():
    assert validate_existing_market_lineage_correction(_correction()) == {
        "valid": True,
        "corrected_other_source_rows": 6758,
        "corrected_source_total": 6297052,
        "methodology_changed": False,
        "authority_changed": False,
    }


@pytest.mark.parametrize("field,value", [
    ("corrected_value", 67458),
    ("corrected_source_total", 6357752),
    ("expected_table_total", 6357752),
])
def test_correction_arithmetic_is_exact(field, value):
    payload = _correction()
    payload["correction"][field] = value
    with pytest.raises(ValueError):
        validate_existing_market_lineage_correction(payload)


def test_correction_cannot_promote_inputs_outcomes_or_procurement():
    payload = _correction()
    payload["preserved_conclusions"]["strict_historical_market_input_lineage_available"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_correction(payload)


def test_finding_id_correction_is_exact_and_preserves_arithmetic():
    assert validate_existing_market_lineage_finding_id_correction(_finding_id_correction()) == {
        "valid": True,
        "corrected_finding_id": "P3-EMLI-001",
        "corrected_source_total": 6297052,
        "methodology_changed": False,
        "authority_changed": False,
    }


def test_finding_id_correction_cannot_change_data_method_or_authority():
    payload = _finding_id_correction()
    payload["correction"]["corrected_value"] = "P3-INV-001"
    with pytest.raises(ValueError):
        validate_existing_market_lineage_finding_id_correction(payload)
    payload = _finding_id_correction()
    payload["controls"]["data_changed"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_finding_id_correction(payload)
    payload = _correction()
    payload["authority"]["historical_outcome_access_authorized"] = True
    with pytest.raises(ValueError):
        validate_existing_market_lineage_correction(payload)
