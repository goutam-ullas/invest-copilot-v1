from __future__ import annotations

import json

import pytest

from app.fund_policy import (
    DEFAULT_OWNER_PROFILE_PATH,
    load_owner_profile,
    validate_owner_profile,
)


def test_pilot_profile_records_confirmed_owner_answers_without_closing_open_facts():
    profile = load_owner_profile()

    assert profile.profile_id == "pilot_project_owner_personal_fund"
    assert profile.capital_scope_mode == "starting_portfolios_only"
    assert profile.exact_deployable_capital is None
    assert profile.planning_range_upper_reference == 1_000_000
    assert profile.planning_range_binding is False
    assert profile.base_currency == "EUR"
    assert profile.tax_residence_country_code == "NL"
    assert profile.other_tax_jurisdictions == ()
    assert profile.custodians[0]["provider"] == "IBKR Ireland"
    assert profile.liabilities_confirmed is True
    assert profile.relevant_liabilities == ()
    assert profile.liquidity_needs_confirmed is True
    assert profile.planned_withdrawals == ()
    assert profile.minimum_owner_liquidity_reserve_amount == 0
    assert profile.minimum_owner_liquidity_reserve_currency == "EUR"
    assert profile.emergency_reserve_location == "outside_mandate"
    assert profile.owner_is_sole_decision_maker is True
    assert profile.owner_is_sole_execution_authority is True
    assert profile.other_owners_or_approval_authorities == ()
    assert set(profile.instrument_permissions) == {
        "individual_public_stocks",
        "etfs_and_mutual_funds",
        "government_and_corporate_bonds",
        "gold_and_commodities",
        "reits",
        "cryptoassets",
        "private_and_illiquid_investments",
        "short_selling",
        "margin_and_leverage",
        "options",
        "futures_and_other_derivatives",
    }
    assert set(profile.instrument_permissions.values()) == {"allowed_subject_to_policy_and_gates"}
    assert profile.legal_structure == "personal_individual_brokerage_mandate"
    assert profile.additional_capital_source == "same_owner_only"
    assert profile.future_owner_structure == "separate_owner_mandates"
    assert profile.pooled_outside_capital_intended is False

    mandate = profile.mandate_inputs()
    assert mandate.capital is None
    assert mandate.base_currency == "EUR"
    assert mandate.tax_jurisdiction == "NL"
    assert mandate.liabilities_confirmed is True
    assert mandate.liquidity_needs_confirmed is True


def test_profile_rejects_credential_fields(tmp_path):
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["custodians"][0]["api_token"] = "do-not-store-this"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="credential_key_prohibited"):
        load_owner_profile(path)


def test_profile_requires_one_primary_portfolio():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["starting_portfolios"][0]["primary"] = False

    assert "exactly_one_primary_starting_portfolio_required" in validate_owner_profile(payload)


def test_new_owner_is_onboarded_by_profile_only(tmp_path):
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["profile_id"] = "example_second_owner"
    payload["owner"]["reference"] = "contact@example.com"
    payload["mandate"]["base_currency"] = "USD"
    payload["mandate"]["tax"]["residence_country_code"] = "DE"
    payload["mandate"]["tax"]["residence_label"] = "Germany"
    payload["starting_portfolios"][0]["lookup"]["value"] = "contact@example.com"
    path = tmp_path / "second-owner.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    profile = load_owner_profile(path)

    assert profile.profile_id == "example_second_owner"
    assert profile.primary_portfolio_email == "contact@example.com"
    assert profile.base_currency == "USD"
    assert profile.tax_residence_country_code == "DE"
