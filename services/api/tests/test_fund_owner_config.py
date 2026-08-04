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
    assert profile.tax_reserve_retained_within_mandate is True
    assert profile.tax_payment_source == "outside_mandate"
    assert profile.tax_reserve_methodology == "conservative_box3_estimate"
    assert profile.tax_reserve_status == "amount_confirmed"
    assert profile.tax_reserve_amount == 3036.01
    assert profile.tax_reserve_currency == "EUR"
    assert profile.tax_reserve_evidence_path == "docs/fund/nl-box3-tax-reserve-2026-08-04.json"
    assert len(profile.tax_reserve_evidence_sha256) == 64
    assert profile.custodians[0]["provider"] == "IBKR Ireland"
    assert profile.liabilities_confirmed is True
    assert profile.relevant_liabilities == ()
    assert profile.liquidity_needs_confirmed is True
    assert profile.planned_withdrawals == ()
    assert profile.minimum_owner_liquidity_reserve_amount == 0
    assert profile.minimum_owner_liquidity_reserve_currency == "EUR"
    assert profile.emergency_reserve_location == "outside_mandate"
    assert profile.primary_objective == "maximize_after_cost_after_tax_real_geometric_return"
    assert profile.objective_currency == "EUR"
    assert profile.measurement_horizon_years == 10
    assert profile.cash_hurdle_reference == "policy_currency_cash_or_short_government_bills"
    assert profile.cash_hurdle_spread == 0.025
    assert profile.inflation_hurdle_reference == "owner_residence_or_policy_currency_inflation"
    assert profile.inflation_hurdle_spread == 0.03
    assert profile.evaluation_rolling_years == 7
    assert profile.evaluate_complete_market_cycles is True
    assert profile.target_annualized_volatility == 0.08
    assert profile.hard_annualized_volatility_ceiling == 0.10
    assert profile.portfolio_drawdown_review_limit == 0.20
    assert profile.pilot_drawdown_stop_and_review == 0.15
    assert profile.single_issuer_limit_after_transition == 0.05
    assert profile.leverage_requires_separate_approval is True
    assert profile.derivatives_require_separate_approval is True
    assert profile.shorting_requires_separate_approval is True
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
    assert profile.review_model_type == "process_separated_codex_adversarial_review"
    assert profile.review_is_advisory_only is True
    assert profile.owner_has_final_decision_authority is True
    assert profile.separate_review_task_required is True
    assert profile.frozen_evidence_required is True
    assert profile.written_findings_and_disposition_required is True
    assert "qualified_tax_advice" in profile.review_cannot_substitute_for
    assert "candidate_admission" in profile.review_required_before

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


def test_profile_rejects_weaker_review_or_inverted_volatility_limits():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["governance"]["independent_review"]["frozen_evidence_required"] = False
    payload["mandate"]["risk_limits"]["target_annualized_volatility"] = 0.12

    issues = validate_owner_profile(payload)

    assert "independent_review_frozen_evidence_required_must_be_true" in issues
    assert "target_volatility_exceeds_hard_ceiling" in issues


def test_profile_rejects_missing_or_unknown_review_boundaries():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["governance"]["independent_review"]["cannot_substitute_for"] = [
        "broker_or_custodian_reconciliation",
        "unknown_assurance",
    ]
    payload["governance"]["independent_review"]["required_before"] = [
        "policy_approval",
        "policy_approval",
        "pilot_authorization",
    ]

    issues = validate_owner_profile(payload)

    assert "independent_review_cannot_substitute_for_must_match_required_set" in issues
    assert "independent_review_required_before_duplicates_prohibited" in issues
    assert "independent_review_required_before_must_match_required_set" in issues


def test_profile_rejects_nonfinite_boolean_and_malformed_nested_values():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["mandate"]["capital_scope"]["planning_range"]["upper_reference"] = float("inf")
    payload["mandate"]["liquidity"]["minimum_owner_reserve"]["amount"] = True
    payload["mandate"]["risk_limits"]["pilot_drawdown_stop_and_review"] = 0.25
    payload["starting_portfolios"].append("not-an-object")
    payload["custodians"].append("not-an-object")

    issues = validate_owner_profile(payload)

    assert "invalid_planning_range_upper_reference" in issues
    assert "invalid_minimum_owner_reserve_amount" in issues
    assert "pilot_drawdown_exceeds_portfolio_review_limit" in issues
    assert "starting_portfolio_objects_required" in issues
    assert "custodian_objects_required" in issues


def test_new_owner_is_onboarded_by_profile_only(tmp_path):
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["profile_id"] = "example_second_owner"
    payload["owner"]["reference"] = "contact@example.com"
    payload["mandate"]["base_currency"] = "USD"
    payload["mandate"]["objective"]["currency"] = "USD"
    payload["mandate"]["objective"]["primary"] = "preserve_capital_and_maximize_after_cost_real_geometric_return"
    payload["mandate"]["risk_limits"]["target_annualized_volatility"] = 0.05
    payload["mandate"]["risk_limits"]["hard_annualized_volatility_ceiling"] = 0.07
    payload["mandate"]["risk_limits"]["portfolio_drawdown_review_limit"] = 0.12
    payload["mandate"]["risk_limits"]["pilot_drawdown_stop_and_review"] = 0.08
    payload["mandate"]["risk_limits"]["single_issuer_limit_after_transition"] = 0.03
    payload["mandate"]["tax"]["residence_country_code"] = "DE"
    payload["mandate"]["tax"]["residence_label"] = "Germany"
    payload["custodians"][0]["provider"] = "Example German Broker"
    payload["custodians"][0]["country_code"] = "DE"
    payload["governance"]["independent_review"]["model"] = "named_human_adversarial_review"
    payload["starting_portfolios"][0]["lookup"]["value"] = "contact@example.com"
    path = tmp_path / "second-owner.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    profile = load_owner_profile(path)

    assert profile.profile_id == "example_second_owner"
    assert profile.primary_portfolio_email == "contact@example.com"
    assert profile.base_currency == "USD"
    assert profile.tax_residence_country_code == "DE"
    assert profile.primary_objective == "preserve_capital_and_maximize_after_cost_real_geometric_return"
    assert profile.hard_annualized_volatility_ceiling == 0.07
    assert profile.single_issuer_limit_after_transition == 0.03
    assert profile.custodians[0]["provider"] == "Example German Broker"
    assert profile.review_model_type == "named_human_adversarial_review"


def test_owner_profile_limits_configure_tournament():
    profile = load_owner_profile()

    config = profile.tournament_config()

    assert config.volatility_ceiling == profile.hard_annualized_volatility_ceiling
    assert config.drawdown_review_limit == profile.portfolio_drawdown_review_limit


def test_profile_rejects_contradictory_authority_and_legal_structure():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["governance"]["other_owners_or_approval_authorities"] = ["committee"]
    payload["structure"]["legal_structure"] = "pooled_fund"

    issues = validate_owner_profile(payload)

    assert "sole_decision_maker_cannot_have_other_authorities" in issues
    assert "pooled_fund_requires_pooled_vehicle_owner" in issues
    assert "pooled_fund_requires_outside_capital_structure" in issues
    assert "pooled_fund_requires_pooled_vehicle_structure" in issues
    assert "pooled_fund_requires_pooled_capital_intent" in issues


def test_profile_id_cannot_escape_owner_evidence_root():
    payload = json.loads(DEFAULT_OWNER_PROFILE_PATH.read_text(encoding="utf-8"))
    payload["profile_id"] = "../../outside"

    assert "profile_id_must_be_safe_lowercase_identifier" in validate_owner_profile(payload)
