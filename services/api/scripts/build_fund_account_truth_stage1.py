"""Build the bounded Stage 1 account-truth artifact from the read-only audit.

This script does not connect to a broker, mutate storage, create orders, or
represent an unsigned machine report as a completed reconciliation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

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


def _tax_reserve_evidence_valid(owner_profile: OwnerProfile | None) -> bool:
    if (
        owner_profile is None
        or owner_profile.tax_reserve_amount is None
        or not owner_profile.tax_reserve_evidence_path
        or not owner_profile.tax_reserve_evidence_sha256
    ):
        return False
    repository_root = pathlib.Path(__file__).resolve().parents[3]
    evidence_path = (repository_root / owner_profile.tax_reserve_evidence_path).resolve()
    try:
        evidence_path.relative_to(repository_root)
        data = evidence_path.read_bytes()
        payload = json.loads(data.decode("utf-8"))
        artifact_reserve = float(
            payload.get("calculation", {}).get("provisional_reserve_eur")
        )
    except (TypeError, ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    assumptions = owner_profile.tax_reserve_planning_assumptions
    return bool(
        hashlib.sha256(data).hexdigest() == owner_profile.tax_reserve_evidence_sha256
        and payload.get("schema_version") == "1.0"
        and payload.get("artifact") == "provisional_nl_box3_tax_reserve"
        and payload.get("owner_profile_id") == owner_profile.profile_id
        and payload.get("assessment_year") == assumptions.get("assessment_year")
        and payload.get("currency") == owner_profile.tax_reserve_currency
        and abs(artifact_reserve - owner_profile.tax_reserve_amount) <= 0.005
        and payload.get("controls", {}).get("capital_deployment_authorized") is False
        and payload.get("controls", {}).get("orders_created") is False
    )


def _sha256_digest(value: Any) -> bool:
    text = str(value or "").lower()
    return len(text) == 64 and all(character in "0123456789abcdef" for character in text)


def _deployable_arithmetic_valid(payload: Mapping[str, Any]) -> bool:
    calculation = payload.get("calculation", {})
    try:
        net_nav = float(calculation["reconciled_net_broker_nav_eur"])
        tax = float(calculation["less_tax_reserve_eur"])
        liquidity = float(calculation["less_owner_liquidity_reserve_eur"])
        liabilities = float(calculation["less_additional_liabilities_eur"])
        deployable = float(calculation["deployable_capital_eur"])
    except (KeyError, TypeError, ValueError):
        return False
    values = (net_nav, tax, liquidity, liabilities, deployable)
    return bool(
        all(math.isfinite(value) and value >= 0 for value in values)
        and abs(net_nav - tax - liquidity - liabilities - deployable) <= 0.005
    )


def _deployable_capital_artifact_valid(
    payload: Mapping[str, Any] | None,
    *,
    reconciliation_valid: bool,
    reconciliation: Mapping[str, Any] | None,
    owner_profile: OwnerProfile | None,
) -> bool:
    return bool(
        reconciliation_valid
        and isinstance(payload, Mapping)
        and isinstance(reconciliation, Mapping)
        and owner_profile is not None
        and payload.get("schema_version") == "1.0"
        and payload.get("artifact") == "stage_1_deployable_capital_calculation"
        and payload.get("owner_profile_id") == owner_profile.profile_id
        and payload.get("statement_date") == reconciliation.get("statement_end_date")
        and payload.get("currency") == owner_profile.base_currency
        and payload.get("status")
        == "calculated_pending_independent_review_and_owner_signature"
        and payload.get("calculation", {}).get("less_tax_reserve_eur")
        == owner_profile.tax_reserve_amount
        and payload.get("calculation", {}).get("less_owner_liquidity_reserve_eur")
        == owner_profile.minimum_owner_liquidity_reserve_amount
        and payload.get("calculation", {}).get("less_additional_liabilities_eur") == 0.0
        and _deployable_arithmetic_valid(payload)
        and payload.get("dependencies", {}).get("tax_reserve_sha256")
        == owner_profile.tax_reserve_evidence_sha256
        and _sha256_digest(
            payload.get("dependencies", {}).get("input_account_truth_sha256")
        )
        and _sha256_digest(
            payload.get("dependencies", {}).get("latest_ibkr_partition_sha256")
        )
        and payload.get("gates", {}).get("S1_E08") == "open"
        and payload.get("gates", {}).get("capital_deployment_authorized") is False
        and payload.get("controls", {}).get("read_only") is True
        and payload.get("controls", {}).get("orders_created") is False
        and payload.get("controls", {}).get("symbols_included") is False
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
    exception_register_sha256: str | None = None,
    reconciliation: Mapping[str, Any] | None = None,
    activity_position_roll: Mapping[str, Any] | None = None,
    external_mark_check: Mapping[str, Any] | None = None,
    realized_results: Mapping[str, Any] | None = None,
    deployable_capital: Mapping[str, Any] | None = None,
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

    reconciliation_valid = bool(
        isinstance(reconciliation, Mapping)
        and reconciliation.get("schema_version") == "1.0"
        and reconciliation.get("artifact") == "stage_1_ibkr_reconciliation"
        and owner_profile is not None
        and reconciliation.get("owner_profile_id") == owner_profile.profile_id
        and reconciliation.get("statement_end_date")
        == (evidence_validation.summary.get("coverage_end") if evidence_validation else None)
        and reconciliation.get("source_evidence", {}).get("intake_complete") is True
        and reconciliation.get("controls", {}).get("read_only") is True
        and reconciliation.get("controls", {}).get("database_mutation_performed") is False
        and reconciliation.get("controls", {}).get("orders_created") is False
        and reconciliation.get("controls", {}).get("raw_records_included") is False
        and reconciliation.get("controls", {}).get("account_ids_included") is False
        and reconciliation.get("controls", {}).get("symbols_included") is False
    )
    reconciliation_blockers: set[str] = set()
    if reconciliation is not None and not reconciliation_valid:
        reconciliation_blockers.add("stage1_reconciliation_artifact_invalid_or_unbound")
    activity_roll_valid = bool(
        reconciliation_valid
        and isinstance(activity_position_roll, Mapping)
        and activity_position_roll.get("schema_version") == "1.0"
        and activity_position_roll.get("artifact") == "stage_1_ibkr_activity_position_roll"
        and activity_position_roll.get("owner_profile_id") == owner_profile.profile_id
        and activity_position_roll.get("coverage_end") == reconciliation.get("statement_end_date")
        and activity_position_roll.get("status") == "reconciled_from_archive_closing_snapshot"
        and activity_position_roll.get("identity_mismatch_count") == 0
        and activity_position_roll.get("controls", {}).get("read_only") is True
        and activity_position_roll.get("controls", {}).get("database_mutation_performed") is False
        and activity_position_roll.get("controls", {}).get("orders_created") is False
        and activity_position_roll.get("controls", {}).get("symbols_included") is False
    )
    external_mark_check_valid = bool(
        reconciliation_valid
        and isinstance(external_mark_check, Mapping)
        and external_mark_check.get("schema_version") == "1.0"
        and external_mark_check.get("artifact") == "stage_1_external_mark_reasonableness_check"
        and external_mark_check.get("owner_profile_id") == owner_profile.profile_id
        and external_mark_check.get("statement_date") == reconciliation.get("statement_end_date")
        and external_mark_check.get("status") == "reconciled"
        and external_mark_check.get("security_count")
        == external_mark_check.get("matched_security_count")
        and external_mark_check.get("matched_exposure_ratio") == 1.0
        and external_mark_check.get("controls", {}).get("read_only") is True
        and external_mark_check.get("controls", {}).get("orders_created") is False
        and external_mark_check.get("controls", {}).get("symbols_included") is False
    )
    realized_results_valid = bool(
        reconciliation_valid
        and isinstance(realized_results, Mapping)
        and realized_results.get("schema_version") == "1.0"
        and realized_results.get("artifact") == "stage_1_ibkr_realized_results_reconciliation"
        and realized_results.get("owner_profile_id") == owner_profile.profile_id
        and realized_results.get("coverage_end") == reconciliation.get("statement_end_date")
        and realized_results.get("status") == "reconciled"
        and realized_results.get("archive_2021", {}).get("within_tolerance") is True
        and realized_results.get("online_2022_current", {}).get("security_realized_max_abs_difference_eur") == 0.0
        and realized_results.get("controls", {}).get("read_only") is True
        and realized_results.get("controls", {}).get("orders_created") is False
        and realized_results.get("controls", {}).get("symbols_included") is False
    )
    deployable_capital_valid = _deployable_capital_artifact_valid(
        deployable_capital,
        reconciliation_valid=reconciliation_valid,
        reconciliation=reconciliation,
        owner_profile=owner_profile,
    )
    if activity_position_roll is not None and not activity_roll_valid:
        reconciliation_blockers.add("stage1_activity_position_roll_invalid_or_unbound")
    if external_mark_check is not None and not external_mark_check_valid:
        reconciliation_blockers.add("stage1_external_mark_check_invalid_or_unbound")
    if realized_results is not None and not realized_results_valid:
        reconciliation_blockers.add("stage1_realized_results_artifact_invalid_or_unbound")
    if deployable_capital is not None and not deployable_capital_valid:
        reconciliation_blockers.add("stage1_deployable_capital_artifact_invalid_or_unbound")
    if (
        exception_validation is not None
        and exception_validation.complete
        and not _sha256_digest(exception_register_sha256)
    ):
        reconciliation_blockers.add("closed_exception_register_hash_missing_or_invalid")
    if reconciliation_valid:
        closed_exception_ids = set(
            exception_validation.summary.get("closed_ids", [])
            if exception_validation is not None else []
        )
        position_reconciliation = reconciliation["positions"]
        if str(position_reconciliation.get("status") or "").startswith("reconciled"):
            blockers = []
            stale_records_dispositioned = "S1-E02" in closed_exception_ids
            if (
                position_reconciliation.get("database_only_stale_record_count")
                and not stale_records_dispositioned
            ):
                blockers.append("stale_database_position_records_require_owner_disposition")
            coverage["positions"] = _coverage(
                (
                    "reconciled_owner_disposition_accepted"
                    if stale_records_dispositioned
                    else position_reconciliation["status"]
                ),
                {
                    **coverage["positions"]["evidence"],
                    "broker_name_count": position_reconciliation.get("broker_name_count"),
                    "exact_quantity_match_count": position_reconciliation.get("exact_quantity_match_count"),
                    "database_only_stale_record_count": position_reconciliation.get("database_only_stale_record_count"),
                    "database_only_stale_marked_exposure_eur": position_reconciliation.get("database_only_stale_marked_exposure_eur"),
                    "database_only_stale_records_owner_disposition_accepted": stale_records_dispositioned,
                    "position_value_to_nav_max_abs_difference_eur": position_reconciliation.get("position_value_to_nav_max_abs_difference_eur"),
                },
                blockers,
            )
        cash_reconciliation = reconciliation["cash"]
        if cash_reconciliation.get("status") == "reconciled":
            coverage["cash"] = _coverage(
                "reconciled",
                {
                    "currency_breakdown_available": True,
                    "online_currency_roll_count": cash_reconciliation.get("online_currency_roll_count"),
                    "online_max_abs_roll_residual": cash_reconciliation.get("online_max_abs_roll_residual"),
                    "archive_max_abs_roll_residual": cash_reconciliation.get("archive", {}).get("max_abs_residual"),
                    "latest_currency_to_base_difference_eur": cash_reconciliation.get("latest_currency_to_base_difference_eur"),
                },
                [],
            )
        liability_reconciliation = reconciliation["liabilities_and_settlement"]
        if str(liability_reconciliation.get("status") or "").startswith("reconciled"):
            coverage["liabilities"] = _coverage(
                liability_reconciliation["status"],
                {
                    "negative_cash_eur": liability_reconciliation.get("negative_cash_eur"),
                    "negative_interest_accrual_eur": liability_reconciliation.get("negative_interest_accrual_eur"),
                    "unbooked_trade_count": liability_reconciliation.get("unbooked_trade_count"),
                    "unsettled_transfer_count": liability_reconciliation.get("unsettled_transfer_count"),
                },
                [],
            )
        activity_reconciliation = reconciliation["transactions_and_activity"]
        if activity_reconciliation.get("status") in {
            "broker_history_classified", "canonical_ledger_materialized",
        }:
            ledger_materialized = (
                activity_reconciliation.get("status") == "canonical_ledger_materialized"
                and activity_reconciliation.get("ledger_lineage_valid") is True
            )
            coverage["transactions"] = _coverage(
                (
                    "canonical_ledger_position_roll_reconciled_from_archive_close"
                    if ledger_materialized and activity_roll_valid
                    else "canonical_ledger_materialized"
                    if ledger_materialized
                    else "broker_history_reconciled_internal_ledger_pending"
                ),
                {
                    **coverage["transactions"]["evidence"],
                    "broker_activity": activity_reconciliation.get("online"),
                    "archive_required_sections_present": activity_reconciliation.get("archive_required_sections_present"),
                    "ledger_row_count": activity_reconciliation.get("ledger_row_count"),
                    "unique_event_id_count": activity_reconciliation.get("unique_event_id_count"),
                    "ledger_category_counts": activity_reconciliation.get("category_counts"),
                    "position_roll_partition_count": activity_position_roll.get("partition_roll_count") if activity_roll_valid else None,
                    "position_roll_identity_mismatch_count": activity_position_roll.get("identity_mismatch_count") if activity_roll_valid else None,
                    "position_roll_start": activity_position_roll.get("position_roll_start") if activity_roll_valid else None,
                },
                [] if ledger_materialized else ["canonical_transaction_ledger_not_materialized"],
            )
            coverage["transfers_income_corporate_actions"] = _coverage(
                "broker_history_classified",
                {
                    "transfers_classified": True,
                    "income_classified": True,
                    "corporate_actions_classified": True,
                },
                [],
            )
        lot_reconciliation = reconciliation["tax_lots_and_realized_results"]
        if lot_reconciliation.get("status") in {
            "open_lots_reconciled_realized_results_pending",
            "open_lots_and_online_security_realized_reconciled_archive_realized_pending",
        }:
            coverage["tax_lots"] = _coverage(
                (
                    "open_lots_and_realized_results_reconciled"
                    if realized_results_valid else lot_reconciliation["status"]
                ),
                {
                    "current_open_lot_count": lot_reconciliation.get("current_open_lot_count"),
                    "current_lots_with_cost_basis_count": lot_reconciliation.get("current_lots_with_cost_basis_count"),
                    "current_lots_with_open_date_count": lot_reconciliation.get("current_lots_with_open_date_count"),
                    "realized_summary_row_count": lot_reconciliation.get("realized_summary_row_count"),
                    "online_security_realized_max_abs_difference_eur": lot_reconciliation.get("online_security_realized_max_abs_difference_eur"),
                    "archive_realized_base_currency_reproduction_pending": not realized_results_valid,
                    "archive_realized_difference_eur": realized_results.get("archive_2021", {}).get("difference_eur") if realized_results_valid else None,
                    "archive_realized_tolerance_eur": realized_results.get("archive_2021", {}).get("tolerance_eur") if realized_results_valid else None,
                    "realized_fx_reference": realized_results.get("fx_reference", {}).get("series_id") if realized_results_valid else None,
                },
                [] if realized_results_valid else ["realized_results_reconciliation_pending"],
            )
        mark_reconciliation = reconciliation["marks_and_fx"]
        if mark_reconciliation.get("status") == "broker_statement_reconciled_external_marks_pending":
            coverage["marks"] = _coverage(
                (
                    "broker_and_external_marks_reconciled"
                    if external_mark_check_valid else mark_reconciliation["status"]
                ),
                {
                    "canonical_source": "ibkr_statement_close",
                    "canonical_status": "current_statement",
                    "nav_component_difference_eur": mark_reconciliation.get("nav_component_difference_eur"),
                    "position_value_to_nav_max_abs_difference_eur": mark_reconciliation.get("position_value_to_nav_max_abs_difference_eur"),
                    "required_fx_rate_missing_count": mark_reconciliation.get("required_fx_rate_missing_count"),
                    "external_source": external_mark_check.get("source") if external_mark_check_valid else None,
                    "external_matched_security_count": external_mark_check.get("matched_security_count") if external_mark_check_valid else None,
                    "external_matched_exposure_ratio": external_mark_check.get("matched_exposure_ratio") if external_mark_check_valid else None,
                    "external_maximum_abs_difference_fraction": external_mark_check.get("maximum_abs_difference_fraction") if external_mark_check_valid else None,
                },
                [] if external_mark_check_valid else ["external_mark_reasonableness_check_pending"],
            )

    deployable_blocker_set = {
        blocker
        for domain in ("positions", "cash", "liabilities", "transactions", "tax_lots", "marks")
        for blocker in coverage[domain]["blockers"]
    }
    tax_reserve_evidence_valid = _tax_reserve_evidence_valid(owner_profile)
    if owner_profile is None:
        deployable_blocker_set.add("tax_reserve_policy_not_confirmed")
    elif (
        owner_profile.tax_reserve_retained_within_mandate
        and owner_profile.tax_reserve_amount is None
    ):
        deployable_blocker_set.add("tax_reserve_amount_not_determined")
    elif (
        owner_profile.tax_reserve_retained_within_mandate
        and not tax_reserve_evidence_valid
    ):
        deployable_blocker_set.add("tax_reserve_evidence_invalid_or_unbound")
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
    deployable_blocker_set.update(reconciliation_blockers)
    if owner_profile is None or not owner_profile.liquidity_needs_confirmed:
        deployable_blocker_set.add("near_term_liquidity_requirements_not_confirmed")
    deployable_blockers = sorted(deployable_blocker_set)
    coverage["deployable_capital"] = _coverage(
        (
            "calculated_pending_independent_review_and_owner_signature"
            if deployable_capital_valid else "not_determined"
        ),
        {
            "amount": deployable_capital.get("calculation", {}).get("deployable_capital_eur") if deployable_capital_valid else None,
            "currency": deployable_capital.get("currency") if deployable_capital_valid else None,
            "formula": "reconciled_positions_plus_cash_minus_liabilities_minus_reserves",
            "marked_positions_only": (
                None if deployable_capital_valid else canonical.get("net_value")
            ),
            "legacy_database_marked_positions_eur": (
                canonical.get("net_value") if deployable_capital_valid else None
            ),
            "reconciled_net_broker_nav_eur": (
                deployable_capital.get("calculation", {}).get("reconciled_net_broker_nav_eur")
                if deployable_capital_valid else None
            ),
            "tax_reserve": {
                "retained_within_mandate": owner_profile.tax_reserve_retained_within_mandate,
                "payment_source": owner_profile.tax_payment_source,
                "methodology": owner_profile.tax_reserve_methodology,
                "status": owner_profile.tax_reserve_status,
                "amount": owner_profile.tax_reserve_amount,
                "currency": owner_profile.tax_reserve_currency,
                "evidence_path": owner_profile.tax_reserve_evidence_path,
                "evidence_sha256": owner_profile.tax_reserve_evidence_sha256,
                "evidence_valid": tax_reserve_evidence_valid,
            } if owner_profile else None,
        },
        deployable_blockers,
    )

    all_blockers = sorted({
        blocker for domain in coverage.values() for blocker in domain["blockers"]
    } | evidence_blockers | exception_blockers | reconciliation_blockers)
    stage_complete = bool(
        deployable_capital_valid
        and exception_validation is not None
        and exception_validation.complete
        and _sha256_digest(exception_register_sha256)
        and not all_blockers
    )
    if stage_complete:
        coverage["deployable_capital"]["status"] = "reconciled_owner_signed"
    observed_domains = sum(
        domain["status"] not in {"incomplete", "not_observed", "not_classified", "not_determined"}
        for domain in coverage.values()
    )
    return {
        "artifact": {
            "stage": STAGE,
            "owner_profile_id": owner_profile.profile_id if owner_profile else None,
            "generated_at": (
                reconciliation.get("generated_at")
                if reconciliation_valid
                else audit.get("audit", {}).get("as_of") or datetime.now(timezone.utc).isoformat()
            ),
            "account_owner": audit.get("audit", {}).get("email"),
            "source": "scripts.audit_starting_portfolio.audit_starting_portfolio",
            "source_mode": "read_only",
        },
        "stage_assessment": {
            "status": "passed_owner_signed" if stage_complete else "blocked_pending_reconciliation",
            "complete": stage_complete,
            "signed_reconciliation": stage_complete,
            "observed_domain_count": observed_domains,
            "domain_count": len(coverage),
            "exit_criterion": "signed_reconciliation_with_quantified_exceptions_and_sufficient_lot_coverage",
            "exit_criterion_met": stage_complete,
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
            "tax_reserve_retained_within_mandate": owner_profile.tax_reserve_retained_within_mandate if owner_profile else None,
            "tax_payment_source": owner_profile.tax_payment_source if owner_profile else None,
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
        "account_reconciliation": dict(reconciliation) if reconciliation_valid else {
            "status": "not_supplied_or_invalid",
            "raw_records_included": False,
            "account_ids_included": False,
            "symbols_included": False,
        },
        "activity_position_roll": dict(activity_position_roll) if activity_roll_valid else None,
        "external_mark_check": dict(external_mark_check) if external_mark_check_valid else None,
        "realized_results_reconciliation": dict(realized_results) if realized_results_valid else None,
        "deployable_capital_calculation": dict(deployable_capital) if deployable_capital_valid else None,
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
            "exception_register_sha256": (
                exception_register_sha256 if _sha256_digest(exception_register_sha256) else None
            ),
            "private_evidence_directory_committed": False,
        },
        "next_required_evidence": [] if stage_complete else [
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
        "--reconciliation-artifact",
        type=pathlib.Path,
        help="Redacted Stage 1 IBKR reconciliation artifact",
    )
    parser.add_argument("--activity-position-roll", type=pathlib.Path)
    parser.add_argument("--external-mark-check", type=pathlib.Path)
    parser.add_argument("--realized-results", type=pathlib.Path)
    parser.add_argument("--deployable-capital", type=pathlib.Path)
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
        reconciliation = (
            json.loads(args.reconciliation_artifact.read_text(encoding="utf-8"))
            if args.reconciliation_artifact else None
        )
        activity_position_roll = (
            json.loads(args.activity_position_roll.read_text(encoding="utf-8"))
            if args.activity_position_roll else None
        )
        external_mark_check = (
            json.loads(args.external_mark_check.read_text(encoding="utf-8"))
            if args.external_mark_check else None
        )
        realized_results = (
            json.loads(args.realized_results.read_text(encoding="utf-8"))
            if args.realized_results else None
        )
        deployable_capital = (
            json.loads(args.deployable_capital.read_text(encoding="utf-8"))
            if args.deployable_capital else None
        )
        exception_validation = validate_exception_register(
            args.exception_register,
            expected_profile_id=profile.profile_id,
        )
        exception_register_sha256 = hashlib.sha256(
            args.exception_register.read_bytes()
        ).hexdigest()
        report = build_stage1_account_truth(
            audit,
            owner_profile=profile,
            evidence_validation=evidence_validation,
            exception_validation=exception_validation,
            exception_register_sha256=exception_register_sha256,
            reconciliation=reconciliation,
            activity_position_roll=activity_position_roll,
            external_mark_check=external_mark_check,
            realized_results=realized_results,
            deployable_capital=deployable_capital,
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
