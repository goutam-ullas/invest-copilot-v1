"""Build the bounded Stage 1 account-truth artifact from the read-only audit.

This script does not connect to a broker, mutate storage, create orders, or
represent an unsigned machine report as a completed reconciliation.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.audit_starting_portfolio import _ensure_env, audit_starting_portfolio
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, OwnerProfile, load_owner_profile
from app.fund_policy.account_evidence import EvidenceValidation, validate_evidence_manifest
from app.fund_policy.account_exceptions import (
    ExceptionRegisterValidation,
    validate_exception_register,
)
from app.fund_policy.provider_identity import (
    load_snaptrade_identity_evidence,
    verify_snaptrade_ibkr_identity,
)


STAGE = "stage_1_account_truth"
DEFAULT_EXCEPTION_REGISTER_PATH = (
    pathlib.Path(__file__).resolve().parents[3]
    / "docs"
    / "fund"
    / "stage1-exception-register-2026-08-03.json"
)


def _coverage(status: str, evidence: dict[str, Any], blockers: list[str]) -> dict[str, Any]:
    return {
        "status": status,
        "evidence": evidence,
        "blockers": sorted(set(blockers)),
    }


def _portfolio_email(profile: OwnerProfile, override: str | None) -> str:
    if override and override.strip().lower() != profile.primary_portfolio_email:
        raise ValueError("email override must match the owner profile's primary portfolio")
    return override.strip().lower() if override else profile.primary_portfolio_email


def _active_snaptrade_scope(audit: dict[str, Any]) -> tuple[list[str], list[tuple[str, str]]]:
    accounts = audit.get("accounts", {})
    position_accounts = {
        str(account).strip()
        for account in accounts.get("position_accounts", [])
        if str(account).strip()
    }
    as_of_raw = str(audit.get("audit", {}).get("as_of") or "")
    try:
        as_of = datetime.fromisoformat(as_of_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("audit timestamp is required for broker connection freshness") from exc
    if as_of.tzinfo is None:
        raise ValueError("audit timestamp must be timezone-aware")
    freshness_floor = as_of - timedelta(days=45)
    connected_accounts: set[str] = set()
    provider_pairs: set[tuple[str, str]] = set()
    for item in accounts.get("broker_connections", []):
        provider = str(item.get("broker") or "").strip().lower()
        status = str(item.get("status") or "").strip().lower()
        account_id = str(item.get("account_id") or "").strip()
        authorization_id = str(item.get("snaptrade_authorization_id") or "").strip()
        provider_account_id = str(item.get("snaptrade_account_id") or "").strip()
        last_sync_raw = str(item.get("last_sync_at") or "")
        try:
            last_sync = datetime.fromisoformat(last_sync_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if last_sync.tzinfo is None:
            continue
        if (
            provider == "snaptrade"
            and status == "active"
            and account_id
            and authorization_id
            and provider_account_id
            and freshness_floor <= last_sync <= as_of
        ):
            connected_accounts.add(account_id)
            provider_pairs.add((provider_account_id, authorization_id))
    if connected_accounts and not position_accounts.issubset(connected_accounts):
        raise ValueError("stored position accounts do not match active SnapTrade connections")
    if not connected_accounts:
        raise ValueError("active and recently synced SnapTrade account scope is unavailable")
    return sorted(connected_accounts), sorted(provider_pairs)


def build_stage1_account_truth(
    audit: dict[str, Any], *, owner_profile: OwnerProfile | None = None,
    evidence_validation: EvidenceValidation | None = None,
    exception_validation: ExceptionRegisterValidation | None = None,
) -> dict[str, Any]:
    """Summarize reconciliation coverage without carrying raw account records."""
    portfolio = audit.get("portfolio", {})
    evidence = audit.get("evidence", {})
    accounts = audit.get("accounts", {})
    valuations = portfolio.get("valuations", {})
    canonical = valuations.get("canonical", {})
    marks = evidence.get("market_price_marks", {})
    gaps = set(evidence.get("gaps", []))
    transaction_counts = evidence.get("transaction_counts", {})
    scoped_transaction_counts = [
        int(count) for count in transaction_counts.values()
        if isinstance(count, int) and count >= 0
    ]

    positions_blockers: list[str] = []
    if not portfolio.get("positions_count"):
        positions_blockers.append("no_nonzero_positions_observed")
    if "position_snapshot_stale" in gaps:
        positions_blockers.append("position_snapshot_stale")
    positions_status = "observed_not_reconciled" if not positions_blockers else "incomplete"

    transaction_blockers: list[str] = []
    if not evidence.get("transaction_tables"):
        transaction_blockers.append("transaction_ledger_table_not_found")
    if any(count == -1 for count in transaction_counts.values()):
        transaction_blockers.append("transaction_ledger_not_safely_scoped")
    if evidence.get("transaction_tables") and sum(scoped_transaction_counts) == 0:
        transaction_blockers.append("transaction_ledger_empty")

    lot_summary = evidence.get("lots", {})
    realized_summary = evidence.get("realized_gains", {})
    lot_blockers: list[str] = []
    if not lot_summary.get("available"):
        lot_blockers.append("tax_lot_table_not_found")
    elif not lot_summary.get("scoped"):
        lot_blockers.append("tax_lots_not_safely_scoped")
    elif not lot_summary.get("count"):
        lot_blockers.append("tax_lot_history_empty")
    if not realized_summary.get("available") or not realized_summary.get("count"):
        lot_blockers.append("realized_gain_history_missing_or_empty")

    mark_blockers: list[str] = []
    if canonical.get("status") != "current":
        mark_blockers.append(f"canonical_marks_{canonical.get('status') or 'unknown'}")
    if marks.get("symbols_missing"):
        mark_blockers.append("market_price_missing_for_one_or_more_positions")
    if marks.get("symbols_stale"):
        mark_blockers.append("market_price_stale_for_one_or_more_positions")

    snapshot_gap = "cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot" in gaps
    coverage = {
        "positions": _coverage(
            positions_status,
            {
                "nonzero_position_count": portfolio.get("positions_count", 0),
                "position_account_count": accounts.get("count", 0),
                "broker_connection_count": len(accounts.get("broker_connections", [])),
                "broker_snapshot_coverage_ratio": valuations.get("broker_snapshot", {}).get("coverage_ratio"),
            },
            positions_blockers + ["broker_statement_totals_not_independently_matched"],
        ),
        "cash": _coverage(
            "not_observed" if snapshot_gap else "observed_not_reconciled",
            {"amount": None, "currency_breakdown_available": False},
            ["cash_balance_and_sweep_positions_not_available_from_read_only_snapshot"],
        ),
        "liabilities": _coverage(
            "not_observed" if snapshot_gap else "observed_not_reconciled",
            {"amount": None, "margin_debit_observed": False, "accruals_observed": False},
            ["liabilities_margin_and_pending_settlement_not_available_from_read_only_snapshot"],
        ),
        "transactions": _coverage(
            "observed_not_reconciled" if not transaction_blockers else "incomplete",
            {
                "tables_observed": len(evidence.get("transaction_tables", [])),
                "safely_scoped_row_count": sum(scoped_transaction_counts),
            },
            transaction_blockers + ["transaction_totals_not_matched_to_broker_statements"],
        ),
        "transfers_income_corporate_actions": _coverage(
            "not_classified",
            {
                "transfers_classified": False,
                "income_classified": False,
                "corporate_actions_classified": False,
            },
            ["classified_cash_activity_and_corporate_action_ledger_not_available"],
        ),
        "tax_lots": _coverage(
            "observed_not_reconciled" if not lot_blockers else "incomplete",
            {
                "scoped_lot_count": lot_summary.get("count"),
                "first_trade_date": lot_summary.get("first_trade_date"),
                "last_trade_date": lot_summary.get("last_trade_date"),
                "realized_gain_row_count": realized_summary.get("count"),
            },
            lot_blockers + ["tax_lots_not_matched_to_custodian_tax_records"],
        ),
        "marks": _coverage(
            "observed_not_reconciled" if not mark_blockers else "incomplete",
            {
                "canonical_source": canonical.get("source"),
                "canonical_status": canonical.get("status"),
                "positions_covered": marks.get("positions_covered"),
                "positions_total": marks.get("positions_total"),
                "coverage_ratio": marks.get("coverage_ratio"),
                "oldest_mark": marks.get("oldest_mark"),
                "latest_mark": marks.get("latest_mark"),
                "marked_position_net_value": canonical.get("net_value"),
            },
            mark_blockers + ["marks_not_matched_to_broker_statement_close"],
        ),
    }

    deployable_blocker_set = {
        blocker
        for domain in ("positions", "cash", "liabilities", "transactions", "tax_lots", "marks")
        for blocker in coverage[domain]["blockers"]
    } | {"tax_reserve_not_confirmed"}
    evidence_blockers = (
        set(evidence_validation.blockers)
        if evidence_validation is not None
        else {"stage1_evidence_manifest_not_supplied"}
    )
    if evidence_validation is None or not evidence_validation.complete:
        deployable_blocker_set.update(evidence_blockers)
    exception_blockers = (
        set(exception_validation.blockers)
        if exception_validation is not None
        else {"stage1_exception_register_not_supplied"}
    )
    if exception_validation is not None:
        exception_blockers.update(
            f"open_stage1_exception:{exception_id}"
            for exception_id in exception_validation.summary.get("open_blocking_ids", [])
        )
    deployable_blocker_set.update(exception_blockers)
    if owner_profile is None or not owner_profile.liquidity_needs_confirmed:
        deployable_blocker_set.add("near_term_liquidity_requirements_not_confirmed")
    deployable_blockers = sorted(deployable_blocker_set)
    coverage["deployable_capital"] = _coverage(
        "not_determined",
        {
            "amount": None,
            "currency": None,
            "formula": "reconciled_positions_plus_cash_minus_liabilities_minus_reserves",
            "marked_positions_only": canonical.get("net_value"),
        },
        deployable_blockers,
    )

    all_blockers = sorted({
        blocker for domain in coverage.values() for blocker in domain["blockers"]
    } | evidence_blockers | exception_blockers)
    observed_domains = sum(
        domain["status"] == "observed_not_reconciled" for domain in coverage.values()
    )
    return {
        "artifact": {
            "stage": STAGE,
            "owner_profile_id": owner_profile.profile_id if owner_profile else None,
            "generated_at": audit.get("audit", {}).get("as_of") or datetime.now(timezone.utc).isoformat(),
            "account_owner": audit.get("audit", {}).get("email"),
            "source": "scripts.audit_starting_portfolio.audit_starting_portfolio",
            "source_mode": "read_only",
        },
        "stage_assessment": {
            "status": "blocked_pending_reconciliation",
            "complete": False,
            "signed_reconciliation": False,
            "observed_domain_count": observed_domains,
            "domain_count": len(coverage),
            "exit_criterion": "signed_reconciliation_with_quantified_exceptions_and_sufficient_lot_coverage",
            "exit_criterion_met": False,
        },
        "coverage": coverage,
        "owner_mandate_facts": {
            "capital_scope_mode": owner_profile.capital_scope_mode if owner_profile else None,
            "liabilities_confirmed": owner_profile.liabilities_confirmed if owner_profile else False,
            "relevant_liability_count": len(owner_profile.relevant_liabilities) if owner_profile else None,
            "liquidity_needs_confirmed": owner_profile.liquidity_needs_confirmed if owner_profile else False,
            "planned_withdrawal_count": len(owner_profile.planned_withdrawals) if owner_profile else None,
            "minimum_owner_liquidity_reserve": {
                "amount": owner_profile.minimum_owner_liquidity_reserve_amount,
                "currency": owner_profile.minimum_owner_liquidity_reserve_currency,
            } if owner_profile else None,
            "emergency_reserve_location": owner_profile.emergency_reserve_location if owner_profile else None,
        },
        "broker_evidence": (
            evidence_validation.to_dict()
            if evidence_validation is not None else {
                "status": "not_supplied",
                "intake_complete": False,
                "account_reconciled": False,
                "blockers": ["stage1_evidence_manifest_not_supplied"],
                "summary": {
                    "raw_records_included": False,
                    "account_ids_included": False,
                },
            }
        ),
        "exception_register": (
            exception_validation.to_dict()
            if exception_validation is not None else {
                "status": "not_supplied",
                "complete": False,
                "blockers": ["stage1_exception_register_not_supplied"],
                "summary": {"raw_account_records_included": False},
            }
        ),
        "blockers": all_blockers,
        "controls": {
            "broker_sync_performed": False,
            "database_mutation_performed": False,
            "orders_created": False,
            "credentials_included": False,
            "raw_account_records_included": False,
            "capital_deployment_authorized": False,
        },
        "reconciliation_artifacts": {
            "evidence_runbook": "docs/fund/stage1-ibkr-evidence-runbook.md",
            "exception_register": "docs/fund/stage1-exception-register-2026-08-03.json",
            "private_evidence_directory_committed": False,
        },
        "next_required_evidence": [
            "broker_or_custodian_statements_covering all accounts and statement dates",
            "cash, sweep, margin, pending settlement, liabilities, and reserve balances",
            "complete transaction, transfer, income, fee, and corporate-action history",
            "custodian tax-lot and realized-gain records reconciled to positions",
            "statement-close marks reconciled to the canonical mark hierarchy",
            "owner-approved deployable-capital calculation and signed exception register",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the read-only Stage 1 fund account-truth package")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--email", help="Explicit portfolio lookup override")
    parser.add_argument("--region", default="us")
    parser.add_argument(
        "--evidence-manifest",
        type=pathlib.Path,
        help="Private Stage 1 manifest; raw files must remain beside it outside git",
    )
    parser.add_argument(
        "--provider-scope-evidence",
        type=pathlib.Path,
        help="Frozen authenticated SnapTrade scope exported from the credentialed runtime",
    )
    parser.add_argument(
        "--exception-register",
        type=pathlib.Path,
        default=DEFAULT_EXCEPTION_REGISTER_PATH,
        help="Committed Stage 1 reconciliation exception register",
    )
    parser.add_argument("--json-out")
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    try:
        profile = load_owner_profile(args.owner_config)
        email = _portfolio_email(profile, args.email)
        engine = get_engine()
        provider_identity = (
            load_snaptrade_identity_evidence(args.provider_scope_evidence)
            if args.provider_scope_evidence
            else verify_snaptrade_ibkr_identity(engine, email)
        )
        audit = audit_starting_portfolio(engine, email, region=args.region)
        _database_account_ids, expected_connection_pairs = _active_snaptrade_scope(audit)
        expected_account_ids = sorted(provider_identity.native_account_numbers)
        evidence_validation = (
            validate_evidence_manifest(
                args.evidence_manifest,
                expected_profile_id=profile.profile_id,
                expected_owner_email=profile.primary_portfolio_email,
                expected_account_ids=expected_account_ids,
                expected_connection_pairs=expected_connection_pairs,
                provider_identity=provider_identity,
                audit_as_of=audit.get("audit", {}).get("as_of"),
            )
            if args.evidence_manifest else None
        )
        exception_validation = validate_exception_register(
            args.exception_register,
            expected_profile_id=profile.profile_id,
        )
        report = build_stage1_account_truth(
            audit,
            owner_profile=profile,
            evidence_validation=evidence_validation,
            exception_validation=exception_validation,
        )
    except Exception as exc:
        print(f"Stage 1 account-truth build failed: {exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, indent=2, default=str) + "\n"
    print(rendered, end="")
    if args.json_out:
        pathlib.Path(args.json_out).write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
