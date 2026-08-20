"""Validation for V22 BNP managed-futures next-gate status."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-bnp-managed-futures-next-gate-status-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_bnp_managed_futures_next_gate_status"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "direct_evidence_gates_open_not_fit_for_return_test"

AUTHORITY = {
    "source_binding": True,
    "document_status_review": True,
    "liquidity_status_review": True,
    "next_gate_definition": True,
    "account_access": False,
    "historical_return_analysis": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "status",
    "authority",
    "source_references",
    "instrument",
    "gate_status",
    "aggregate_results",
    "next_actions",
}

REQUIRED_SOURCE_REFERENCES = {
    "bnp_execution_evidence_registry",
    "bnp_product_roster",
    "bnp_product_route_evidence",
    "bnp_operational_document_receipt",
    "bnp_index_description_assessment",
    "bnp_liquidity_series_installation",
    "bnp_first_liquidity_observation",
}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _repo_relative(path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError(f"expected repo-relative path, got absolute path: {path}")
    if ".." in candidate.parts:
        raise ValueError(f"unsafe path contains '..': {path}")
    return REPO_ROOT / candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_bnp_next_gate(path: Path = DEFAULT_RECEIPT_PATH) -> list[str]:
    errors: list[str] = []
    data = _load_json(path)

    missing = sorted(TOP_LEVEL_KEYS - set(data))
    extra = sorted(set(data) - TOP_LEVEL_KEYS)
    if missing:
        errors.append(f"missing top-level keys: {missing}")
    if extra:
        errors.append(f"unexpected top-level keys: {extra}")
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("artifact") != ARTIFACT:
        errors.append(f"artifact must be {ARTIFACT}")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        errors.append(f"owner_profile_id must be {OWNER_PROFILE_ID}")
    if data.get("status") != STATUS:
        errors.append(f"status must be {STATUS}")
    if data.get("authority") != AUTHORITY:
        errors.append("authority must exactly match BNP next-gate authority")

    refs = data.get("source_references")
    if not isinstance(refs, dict):
        errors.append("source_references must be a mapping")
        refs = {}
    missing_refs = sorted(REQUIRED_SOURCE_REFERENCES - set(refs))
    if missing_refs:
        errors.append(f"missing source references: {missing_refs}")
    for ref_name, ref in refs.items():
        if not isinstance(ref, dict):
            errors.append(f"source reference {ref_name} must be a mapping")
            continue
        ref_path = ref.get("path")
        digest = ref.get("sha256")
        if not _is_nonempty_text(ref_path):
            errors.append(f"source reference {ref_name} path required")
            continue
        if not isinstance(digest, str) or len(digest) != 64:
            errors.append(f"source reference {ref_name} sha256 required")
            continue
        actual = _repo_relative(ref_path)
        if not actual.exists():
            errors.append(f"source reference {ref_name} path does not exist")
        elif sha256_file(actual) != digest:
            errors.append(f"source reference {ref_name} sha256 mismatch")

    instrument = data.get("instrument")
    if not isinstance(instrument, dict):
        errors.append("instrument must be a mapping")
    else:
        if instrument.get("isin") != "LU3307218399":
            errors.append("instrument.isin mismatch")
        if instrument.get("con_id") != 895175677:
            errors.append("instrument.con_id mismatch")

    gate_status = data.get("gate_status")
    if not isinstance(gate_status, dict):
        errors.append("gate_status must be a mapping")
        gate_status = {}
    liquidity = gate_status.get("liquidity")
    if not isinstance(liquidity, dict):
        errors.append("gate_status.liquidity required")
    else:
        if liquidity.get("eligible_complete_sessions") != 0:
            errors.append("eligible_complete_sessions must remain zero")
        if liquidity.get("required_provisional_complete_sessions") != 5:
            errors.append("required_provisional_complete_sessions must be 5")
        if liquidity.get("required_full_complete_sessions") != 20:
            errors.append("required_full_complete_sessions must be 20")
        if liquidity.get("status") != "LIQUIDITY_CLOCK_ACTIVE_NO_COMPLETE_SESSION":
            errors.append("liquidity status mismatch")
    documents = gate_status.get("documents")
    if not isinstance(documents, dict):
        errors.append("gate_status.documents required")
    else:
        if documents.get("full_prospectus_status") != "UNRESOLVED_NOTICE_ONLY":
            errors.append("documents.full_prospectus_status mismatch")
    methodology = gate_status.get("methodology")
    if not isinstance(methodology, dict):
        errors.append("gate_status.methodology required")
    else:
        if methodology.get("status") != "REQUEST_REQUIRED_NOT_COMPLETE":
            errors.append("methodology status mismatch")
    account = gate_status.get("account_eligibility")
    if not isinstance(account, dict):
        errors.append("gate_status.account_eligibility required")
    else:
        if account.get("status") != "UNRESOLVED_NO_ACCOUNT_MUTATION":
            errors.append("account eligibility status mismatch")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("return_test_status") != "BLOCKED_BEFORE_DIRECT_DATA_FITNESS":
            errors.append("aggregate_results.return_test_status mismatch")
        if aggregate.get("pilot_readiness") != "NOT_READY_FOR_PILOT":
            errors.append("aggregate_results.pilot_readiness must be NOT_READY_FOR_PILOT")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")
        blockers = aggregate.get("open_blockers")
        if not isinstance(blockers, list) or not blockers:
            errors.append("aggregate_results.open_blockers must be nonempty")

    next_actions = data.get("next_actions")
    if not isinstance(next_actions, list) or not next_actions:
        errors.append("next_actions must be nonempty")
    elif not all(_is_nonempty_text(action) for action in next_actions):
        errors.append("next_actions must contain nonempty text")

    return errors


def summarize_bnp_next_gate(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    data = _load_json(path)
    gate = data.get("gate_status") or {}
    aggregate = data.get("aggregate_results") or {}
    liquidity = gate.get("liquidity") or {}
    return {
        "eligible_complete_sessions": liquidity.get("eligible_complete_sessions"),
        "required_provisional_complete_sessions": liquidity.get("required_provisional_complete_sessions"),
        "pilot_readiness": aggregate.get("pilot_readiness"),
        "return_test_status": aggregate.get("return_test_status"),
        "capital_authority_present": aggregate.get("capital_authority_present"),
        "open_blockers": aggregate.get("open_blockers"),
    }
