"""Stage 1 account truth remains bounded by evidence and human reconciliation."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from scripts.build_fund_account_truth_stage1 import (
    DEFAULT_EXCEPTION_REGISTER_PATH,
    _active_snaptrade_scope,
    _portfolio_email,
    _deployable_arithmetic_valid,
    _deployable_capital_artifact_valid,
    _tax_reserve_evidence_valid,
    build_stage1_account_truth,
)
from app.fund_policy.account_evidence import EvidenceValidation
from app.fund_policy.account_exceptions import ExceptionRegisterValidation
from app.fund_policy.owner_config import load_owner_profile

pytestmark = pytest.mark.unit


def test_default_exception_register_is_resolvable():
    assert DEFAULT_EXCEPTION_REGISTER_PATH.is_file()


def test_portfolio_identity_cannot_be_overridden():
    profile = load_owner_profile()

    assert _portfolio_email(profile, None) == "contact@example.com"
    assert _portfolio_email(profile, "contact@example.com") == "contact@example.com"
    with pytest.raises(ValueError, match="must match"):
        _portfolio_email(profile, "contact@example.com")


def test_position_accounts_must_match_authenticated_connections():
    assert _active_snaptrade_scope(_audit()) == (
        ["sensitive-account-id"], [("provider-account-current", "auth-current")]
    )
    audit = _audit()
    audit["accounts"]["position_accounts"] = ["unlinked-account"]

    with pytest.raises(ValueError, match="do not match"):
        _active_snaptrade_scope(audit)


def test_only_active_fresh_ibkr_custody_connections_define_scope():
    audit = _audit()
    audit["accounts"]["broker_connections"].extend([
        {"broker": "plaid", "display_name": "Another Bank", "account_id": "foreign-provider", "status": "active", "last_sync_at": "2026-08-01T00:00:00+00:00"},
        {"broker": "snaptrade", "display_name": "Interactive Brokers - Old", "account_id": "stale-ibkr", "status": "active", "last_sync_at": "2026-01-01T00:00:00+00:00"},
        {"broker": "snaptrade", "display_name": "Interactive Brokers - Disconnected", "account_id": "inactive-ibkr", "status": "disconnected", "last_sync_at": "2026-08-01T00:00:00+00:00"},
    ])

    assert _active_snaptrade_scope(audit) == (
        ["sensitive-account-id"], [("provider-account-current", "auth-current")]
    )


def _audit() -> dict:
    return {
        "audit": {
            "as_of": "2026-08-03T12:00:00+00:00",
            "email": "contact@example.com",
            "read_only": True,
        },
        "accounts": {
            "count": 1,
            "position_accounts": ["sensitive-account-id"],
            "broker_connections": [{
                "broker": "snaptrade",
                "display_name": "Interactive Brokers - Test Account",
                "account_id": "sensitive-account-id",
                "status": "active",
                "last_sync_at": "2026-08-01T00:00:00+00:00",
                "snaptrade_account_id": "provider-account-current",
                "snaptrade_authorization_id": "auth-current",
            }],
        },
        "portfolio": {
            "positions_count": 2,
            "valuations": {
                "broker_snapshot": {"coverage_ratio": 1.0},
                "canonical": {"source": "market_price_daily", "status": "current", "net_value": 300.0},
            },
        },
        "evidence": {
            "lots": {"available": True, "scoped": True, "count": 2, "first_trade_date": "2025-01-01", "last_trade_date": "2026-01-01"},
            "realized_gains": {"available": True, "scoped": True, "count": 1},
            "transaction_tables": ["portfolio_transactions"],
            "transaction_counts": {"portfolio_transactions": 5},
            "market_price_marks": {
                "positions_covered": 2,
                "positions_total": 2,
                "coverage_ratio": 1.0,
                "symbols_missing": [],
                "symbols_stale": [],
                "oldest_mark": "2026-08-01",
                "latest_mark": "2026-08-01",
            },
            "gaps": ["cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot"],
        },
    }


def test_stage1_report_fails_closed_and_does_not_infer_deployable_capital():
    report = build_stage1_account_truth(_audit())

    assert report["stage_assessment"]["status"] == "blocked_pending_reconciliation"
    assert report["stage_assessment"]["complete"] is False
    assert report["stage_assessment"]["signed_reconciliation"] is False
    assert report["coverage"]["positions"]["status"] == "observed_not_reconciled"
    assert report["coverage"]["cash"]["status"] == "not_observed"
    assert report["coverage"]["liabilities"]["status"] == "not_observed"
    assert report["coverage"]["deployable_capital"]["status"] == "not_determined"
    assert report["coverage"]["deployable_capital"]["evidence"]["amount"] is None
    assert report["coverage"]["deployable_capital"]["evidence"]["marked_positions_only"] == 300.0
    assert report["controls"]["capital_deployment_authorized"] is False


def test_stage1_report_summarizes_without_raw_records_or_credentials():
    report = build_stage1_account_truth(_audit())
    rendered = json.dumps(report)

    assert "sensitive-account-id" not in rendered
    assert "position_accounts" not in rendered
    assert "top_positions" not in rendered
    assert report["controls"]["credentials_included"] is False
    assert report["controls"]["raw_account_records_included"] is False


def test_unscoped_or_empty_ledgers_are_explicit_blockers():
    audit = _audit()
    audit["evidence"]["transaction_counts"] = {"portfolio_transactions": -1}
    audit["evidence"]["lots"] = {"available": True, "scoped": False, "count": None}
    audit["evidence"]["realized_gains"] = {"available": False, "scoped": False, "count": None}

    report = build_stage1_account_truth(audit)

    assert "transaction_ledger_not_safely_scoped" in report["coverage"]["transactions"]["blockers"]
    assert "tax_lots_not_safely_scoped" in report["coverage"]["tax_lots"]["blockers"]
    assert "realized_gain_history_missing_or_empty" in report["coverage"]["tax_lots"]["blockers"]


def test_confirmed_owner_liquidity_and_bound_tax_reserve_are_distinct_controls():
    report = build_stage1_account_truth(_audit(), owner_profile=load_owner_profile())
    blockers = report["coverage"]["deployable_capital"]["blockers"]

    assert "near_term_liquidity_requirements_not_confirmed" not in blockers
    assert "tax_reserve_amount_not_determined" not in blockers
    assert "tax_reserve_evidence_invalid_or_unbound" not in blockers
    assert report["owner_mandate_facts"]["planned_withdrawal_count"] == 0
    assert report["owner_mandate_facts"]["minimum_owner_liquidity_reserve"] == {
        "amount": 0.0,
        "currency": "EUR",
    }
    assert report["owner_mandate_facts"]["emergency_reserve_location"] == "outside_mandate"
    assert report["owner_mandate_facts"]["tax_reserve_retained_within_mandate"] is True
    assert report["owner_mandate_facts"]["tax_payment_source"] == "outside_mandate"
    assert report["coverage"]["deployable_capital"]["evidence"]["tax_reserve"]["evidence_valid"] is True


def test_tax_reserve_evidence_hash_is_fail_closed():
    profile = replace(load_owner_profile(), tax_reserve_evidence_sha256="0" * 64)

    assert _tax_reserve_evidence_valid(profile) is False


def test_private_evidence_validation_is_propagated_without_raw_records():
    validation = EvidenceValidation(
        status="blocked",
        complete=False,
        blockers=("missing_evidence_section:cash_report",),
        summary={
            "account_fingerprints": ["pseudonym-only"],
            "raw_records_included": False,
            "account_ids_included": False,
        },
    )

    report = build_stage1_account_truth(
        _audit(), owner_profile=load_owner_profile(), evidence_validation=validation
    )
    rendered = json.dumps(report)

    assert "missing_evidence_section:cash_report" in report["blockers"]
    assert "missing_evidence_section:cash_report" in report["coverage"]["deployable_capital"]["blockers"]
    assert report["broker_evidence"]["summary"]["raw_records_included"] is False
    assert "sensitive-account-id" not in rendered


def test_open_exception_register_is_wired_into_stage_gate():
    validation = ExceptionRegisterValidation(
        status="open",
        complete=False,
        blockers=(),
        summary={
            "open_blocking_ids": ["S1-E03"],
            "raw_account_records_included": False,
        },
    )

    report = build_stage1_account_truth(
        _audit(),
        owner_profile=load_owner_profile(),
        exception_validation=validation,
    )

    assert "open_stage1_exception:S1-E03" in report["blockers"]
    assert "open_stage1_exception:S1-E03" in report["coverage"]["deployable_capital"]["blockers"]
    assert report["exception_register"]["status"] == "open"
    assert report["controls"]["capital_deployment_authorized"] is False


def test_closed_register_requires_hash_before_stage_can_pass():
    validation = ExceptionRegisterValidation(
        status="closed",
        complete=True,
        blockers=(),
        summary={"closed_ids": [f"S1-E{index:02d}" for index in range(1, 9)]},
    )

    report = build_stage1_account_truth(
        _audit(),
        owner_profile=load_owner_profile(),
        exception_validation=validation,
    )

    assert "closed_exception_register_hash_missing_or_invalid" in report["blockers"]
    assert report["stage_assessment"]["complete"] is False


def test_bound_reconciliation_replaces_stale_snapshot_blockers_with_quantified_work():
    evidence = EvidenceValidation(
        status="intake_validated",
        complete=True,
        blockers=(),
        summary={"coverage_end": "2026-08-03"},
    )
    reconciliation = {
        "schema_version": "1.0",
        "artifact": "stage_1_ibkr_reconciliation",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "statement_end_date": "2026-08-03",
        "source_evidence": {"intake_complete": True},
        "positions": {
            "status": "reconciled_with_stale_database_records",
            "broker_name_count": 2,
            "exact_quantity_match_count": 2,
            "database_only_stale_record_count": 1,
            "database_only_stale_marked_exposure_eur": 10.0,
            "position_value_to_nav_max_abs_difference_eur": 0.0,
        },
        "cash": {
            "status": "reconciled",
            "online_currency_roll_count": 2,
            "online_max_abs_roll_residual": 0.0,
            "latest_currency_to_base_difference_eur": 0.0,
            "archive": {"max_abs_residual": 0.004},
        },
        "liabilities_and_settlement": {
            "status": "reconciled_zero_observed",
            "negative_cash_eur": 0.0,
            "negative_interest_accrual_eur": 0.0,
            "unbooked_trade_count": 0,
            "unsettled_transfer_count": 0,
        },
        "transactions_and_activity": {
            "status": "canonical_ledger_materialized",
            "online": {"Trade": {"row_count": 1}},
            "archive_required_sections_present": True,
            "ledger_lineage_valid": True,
            "ledger_row_count": 3,
            "unique_event_id_count": 3,
            "category_counts": {"trade": 3},
        },
        "tax_lots_and_realized_results": {
            "status": "open_lots_and_online_security_realized_reconciled_archive_realized_pending",
            "current_open_lot_count": 2,
            "current_lots_with_cost_basis_count": 2,
            "current_lots_with_open_date_count": 2,
            "realized_summary_row_count": 1,
            "online_security_realized_max_abs_difference_eur": 0.0,
            "archive_realized_base_currency_reproduction_pending": True,
        },
        "marks_and_fx": {
            "status": "broker_statement_reconciled_external_marks_pending",
            "nav_component_difference_eur": 0.0,
            "position_value_to_nav_max_abs_difference_eur": 0.0,
            "required_fx_rate_missing_count": 0,
        },
        "controls": {
            "read_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
        },
    }

    report = build_stage1_account_truth(
        _audit(),
        owner_profile=load_owner_profile(),
        evidence_validation=evidence,
        reconciliation=reconciliation,
    )

    assert report["coverage"]["cash"]["status"] == "reconciled"
    assert report["coverage"]["liabilities"]["status"] == "reconciled_zero_observed"
    assert "position_snapshot_stale" not in report["blockers"]
    assert "transaction_totals_not_matched_to_broker_statements" not in report["blockers"]
    assert report["coverage"]["transactions"]["status"] == "canonical_ledger_materialized"
    assert "canonical_transaction_ledger_not_materialized" not in report["blockers"]
    assert "stale_database_position_records_require_owner_disposition" in report["blockers"]
    assert report["controls"]["capital_deployment_authorized"] is False

    accepted = build_stage1_account_truth(
        _audit(),
        owner_profile=load_owner_profile(),
        evidence_validation=evidence,
        reconciliation=reconciliation,
        exception_validation=ExceptionRegisterValidation(
            status="open",
            complete=False,
            blockers=(),
            summary={"closed_ids": ["S1-E02"], "open_blocking_ids": []},
        ),
    )

    assert accepted["coverage"]["positions"]["status"] == "reconciled_owner_disposition_accepted"
    assert "stale_database_position_records_require_owner_disposition" not in accepted["blockers"]

    with_supplemental_checks = build_stage1_account_truth(
        _audit(),
        owner_profile=load_owner_profile(),
        evidence_validation=evidence,
        reconciliation=reconciliation,
        exception_validation=ExceptionRegisterValidation(
            status="open", complete=False, blockers=(), summary={"closed_ids": []}
        ),
        activity_position_roll={
            "schema_version": "1.0",
            "artifact": "stage_1_ibkr_activity_position_roll",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "coverage_end": "2026-08-03",
            "status": "reconciled_from_archive_closing_snapshot",
            "identity_mismatch_count": 0,
            "partition_roll_count": 5,
            "position_roll_start": "2021-12-31",
            "controls": {
                "read_only": True, "database_mutation_performed": False,
                "orders_created": False, "symbols_included": False,
            },
        },
        external_mark_check={
            "schema_version": "1.0",
            "artifact": "stage_1_external_mark_reasonableness_check",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "statement_date": "2026-08-03",
            "status": "reconciled",
            "security_count": 2,
            "matched_security_count": 2,
            "matched_exposure_ratio": 1.0,
            "source": "fixture",
            "maximum_abs_difference_fraction": 0.01,
            "controls": {"read_only": True, "orders_created": False, "symbols_included": False},
        },
        realized_results={
            "schema_version": "1.0",
            "artifact": "stage_1_ibkr_realized_results_reconciliation",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "coverage_end": "2026-08-03",
            "status": "reconciled",
            "archive_2021": {"within_tolerance": True, "difference_eur": -0.5, "tolerance_eur": 1.0},
            "online_2022_current": {"security_realized_max_abs_difference_eur": 0.0},
            "fx_reference": {"series_id": "fixture"},
            "controls": {"read_only": True, "orders_created": False, "symbols_included": False},
        },
        deployable_capital={
            "schema_version": "1.0",
            "artifact": "stage_1_deployable_capital_calculation",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "statement_date": "2026-08-03",
            "currency": "EUR",
            "status": "calculated_pending_independent_review_and_owner_signature",
            "calculation": {
                "reconciled_net_broker_nav_eur": 103036.01,
                "less_tax_reserve_eur": 3036.01,
                "less_owner_liquidity_reserve_eur": 0.0,
                "less_additional_liabilities_eur": 0.0,
                "deployable_capital_eur": 100000,
            },
            "dependencies": {
                "input_account_truth_sha256": "a" * 64,
                "tax_reserve_sha256": "7212e6f5a71980da2f767699e0d5d096ca50de46b57f0ffab85e22042a9eb542",
                "latest_ibkr_partition_sha256": "b" * 64,
            },
            "gates": {"S1_E08": "open", "capital_deployment_authorized": False},
            "controls": {"read_only": True, "orders_created": False, "symbols_included": False},
        },
    )

    assert with_supplemental_checks["coverage"]["transactions"]["status"] == "canonical_ledger_position_roll_reconciled_from_archive_close"
    assert with_supplemental_checks["coverage"]["marks"]["status"] == "broker_and_external_marks_reconciled"
    assert with_supplemental_checks["coverage"]["tax_lots"]["status"] == "open_lots_and_realized_results_reconciled"
    assert "external_mark_reasonableness_check_pending" not in with_supplemental_checks["blockers"]
    assert "realized_results_reconciliation_pending" not in with_supplemental_checks["blockers"]
    assert with_supplemental_checks["coverage"]["deployable_capital"]["status"] == "calculated_pending_independent_review_and_owner_signature"
    assert with_supplemental_checks["coverage"]["deployable_capital"]["evidence"]["amount"] == 100000


def test_deployable_arithmetic_rejects_superficially_valid_wrong_amount():
    assert _deployable_arithmetic_valid({
        "calculation": {
            "reconciled_net_broker_nav_eur": 100000,
            "less_tax_reserve_eur": 3000,
            "less_owner_liquidity_reserve_eur": 0,
            "less_additional_liabilities_eur": 0,
            "deployable_capital_eur": 100000,
        }
    }) is False


def _valid_deployable_fixture():
    profile = load_owner_profile()
    return {
        "schema_version": "1.0",
        "artifact": "stage_1_deployable_capital_calculation",
        "owner_profile_id": profile.profile_id,
        "statement_date": "2026-08-03",
        "currency": "EUR",
        "status": "calculated_pending_independent_review_and_owner_signature",
        "calculation": {
            "reconciled_net_broker_nav_eur": 103036.01,
            "less_tax_reserve_eur": 3036.01,
            "less_owner_liquidity_reserve_eur": 0.0,
            "less_additional_liabilities_eur": 0.0,
            "deployable_capital_eur": 100000.0,
        },
        "dependencies": {
            "input_account_truth_sha256": "a" * 64,
            "tax_reserve_sha256": profile.tax_reserve_evidence_sha256,
            "latest_ibkr_partition_sha256": "b" * 64,
        },
        "gates": {"S1_E08": "open", "capital_deployment_authorized": False},
        "controls": {"read_only": True, "orders_created": False, "symbols_included": False},
    }


@pytest.mark.parametrize("mutation", ["wrong_arithmetic", "wrong_tax_hash", "missing_source_hash"])
def test_deployable_artifact_validation_fails_closed_on_material_binding_errors(mutation):
    payload = _valid_deployable_fixture()
    if mutation == "wrong_arithmetic":
        payload["calculation"]["deployable_capital_eur"] += 1
    elif mutation == "wrong_tax_hash":
        payload["dependencies"]["tax_reserve_sha256"] = "0" * 64
    else:
        del payload["dependencies"]["latest_ibkr_partition_sha256"]

    assert _deployable_capital_artifact_valid(
        payload,
        reconciliation_valid=True,
        reconciliation={"statement_end_date": "2026-08-03"},
        owner_profile=load_owner_profile(),
    ) is False
