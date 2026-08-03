"""Stage 1 account truth remains bounded by evidence and human reconciliation."""
from __future__ import annotations

import json

import pytest

from scripts.build_fund_account_truth_stage1 import (
    DEFAULT_EXCEPTION_REGISTER_PATH,
    _active_snaptrade_scope,
    _portfolio_email,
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


def test_confirmed_owner_liquidity_is_distinct_from_unreconciled_tax_reserve():
    report = build_stage1_account_truth(_audit(), owner_profile=load_owner_profile())
    blockers = report["coverage"]["deployable_capital"]["blockers"]

    assert "near_term_liquidity_requirements_not_confirmed" not in blockers
    assert "tax_reserve_not_confirmed" in blockers
    assert report["owner_mandate_facts"]["planned_withdrawal_count"] == 0
    assert report["owner_mandate_facts"]["minimum_owner_liquidity_reserve"] == {
        "amount": 0.0,
        "currency": "EUR",
    }
    assert report["owner_mandate_facts"]["emergency_reserve_location"] == "outside_mandate"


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
