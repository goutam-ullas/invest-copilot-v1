"""Validation for V22 first-slate selected research artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-first-slate-selected-research-artifacts-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_first_slate_selected_research_artifacts"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "selected_research_artifacts_2_to_4_installed_no_capital_authority"

AUTHORITY = {
    "research_artifact_binding": True,
    "evidence_classification": True,
    "next_gate_definition": True,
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
    "status",
    "authority",
    "scope",
    "input_references",
    "selected_artifacts",
    "aggregate_results",
    "next_actions",
}

REQUIRED_INPUT_REFERENCES = {
    "candidate_origination_slate_v1",
    "equity_architecture_result_v3",
    "equity_architecture_terminal_assessment",
    "qv_confidence_result_v3",
    "qv_terminal_assessment",
    "qv_holdings_fidelity_result",
    "qv_f3_ledger_declaration",
    "managed_futures_roster",
    "managed_futures_product_route_evidence",
    "managed_futures_bnp_document_receipt",
    "managed_futures_bnp_liquidity_installation",
    "managed_futures_bnp_first_observation",
    "managed_futures_bnp_index_assessment",
    "equity_architecture_ucits_census_result",
    "qv_fidelity_refresh_result",
    "managed_futures_bnp_next_gate_status",
}

REQUIRED_ARTIFACTS = {
    "slate-v1-equity-architecture-exact-ucits",
    "slate-v1-avwc-spyi-qv-fidelity",
    "slate-v1-bnp-managed-futures-direct-evidence",
}

ARTIFACT_KEYS = {
    "queue_rank",
    "candidate_id",
    "registry_idea_id",
    "artifact_type",
    "artifact_path",
    "sha256",
    "current_v22_state",
    "current_decision",
    "next_required_event",
    "capital_authority",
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


def validate_selected_research_artifacts(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> list[str]:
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
        errors.append("authority must exactly match selected-artifact authority")

    scope = data.get("scope")
    if not isinstance(scope, dict):
        errors.append("scope must be a mapping")
    else:
        if scope.get("covered_slate_ranks") != [2, 3, 4]:
            errors.append("scope.covered_slate_ranks must be [2, 3, 4]")
        if scope.get("excluded_rank_1_handled_elsewhere") is not True:
            errors.append("scope.excluded_rank_1_handled_elsewhere must be true")
        if not _is_nonempty_text(scope.get("rank_1_external_session_note")):
            errors.append("scope.rank_1_external_session_note required")

    input_references = data.get("input_references")
    if not isinstance(input_references, dict):
        errors.append("input_references must be a mapping")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(input_references))
        if missing_refs:
            errors.append(f"missing input references: {missing_refs}")
        for ref_name, ref in input_references.items():
            if not isinstance(ref, dict):
                errors.append(f"input reference {ref_name} must be a mapping")
                continue
            ref_path = ref.get("path")
            digest = ref.get("sha256")
            if not isinstance(ref_path, str) or not ref_path:
                errors.append(f"input reference {ref_name} missing path")
                continue
            if not isinstance(digest, str) or len(digest) != 64:
                errors.append(f"input reference {ref_name} missing sha256")
                continue
            actual_path = _repo_relative(ref_path)
            if not actual_path.exists():
                errors.append(f"input reference {ref_name} path does not exist")
                continue
            if sha256_file(actual_path) != digest:
                errors.append(f"input reference {ref_name} sha256 mismatch")

    artifacts = data.get("selected_artifacts")
    if not isinstance(artifacts, list) or len(artifacts) != 3:
        errors.append("selected_artifacts must contain exactly three entries")
        artifacts = []

    observed_ids: set[str] = set()
    queue_ranks: list[int] = []
    for index, item in enumerate(artifacts):
        if not isinstance(item, dict):
            errors.append(f"selected_artifact_{index} must be a mapping")
            continue
        missing_item_keys = sorted(ARTIFACT_KEYS - set(item))
        extra_item_keys = sorted(set(item) - ARTIFACT_KEYS)
        if missing_item_keys:
            errors.append(
                f"selected_artifact_{index} missing keys: {missing_item_keys}"
            )
        if extra_item_keys:
            errors.append(
                f"selected_artifact_{index} unexpected keys: {extra_item_keys}"
            )

        candidate_id = item.get("candidate_id")
        if not _is_nonempty_text(candidate_id):
            errors.append(f"selected_artifact_{index} candidate_id required")
        else:
            observed_ids.add(str(candidate_id))

        queue_rank = item.get("queue_rank")
        if not isinstance(queue_rank, int):
            errors.append(f"{candidate_id} queue_rank must be int")
        else:
            queue_ranks.append(queue_rank)

        artifact_path = item.get("artifact_path")
        digest = item.get("sha256")
        if not isinstance(artifact_path, str) or not artifact_path:
            errors.append(f"{candidate_id} artifact_path required")
        elif not isinstance(digest, str) or len(digest) != 64:
            errors.append(f"{candidate_id} sha256 required")
        else:
            actual_path = _repo_relative(artifact_path)
            if not actual_path.exists():
                errors.append(f"{candidate_id} artifact_path does not exist")
            elif sha256_file(actual_path) != digest:
                errors.append(f"{candidate_id} artifact sha256 mismatch")

        if item.get("capital_authority") is not False:
            errors.append(f"{candidate_id} capital_authority must be false")
        for text_key in (
            "registry_idea_id",
            "artifact_type",
            "current_v22_state",
            "current_decision",
            "next_required_event",
        ):
            if not _is_nonempty_text(item.get(text_key)):
                errors.append(f"{candidate_id} {text_key} required")

    if observed_ids != REQUIRED_ARTIFACTS:
        errors.append("selected_artifact candidate IDs mismatch")
    if sorted(queue_ranks) != [2, 3, 4]:
        errors.append("selected_artifact queue ranks must be [2, 3, 4]")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("installed_artifact_count") != len(artifacts):
            errors.append("aggregate_results.installed_artifact_count mismatch")
        if aggregate.get("covered_queue_ranks") != [2, 3, 4]:
            errors.append("aggregate_results.covered_queue_ranks mismatch")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")
        if aggregate.get("rank_1_excluded_by_owner_direction") is not True:
            errors.append(
                "aggregate_results.rank_1_excluded_by_owner_direction must be true"
            )

    next_actions = data.get("next_actions")
    if not isinstance(next_actions, list) or not next_actions:
        errors.append("next_actions must be a nonempty list")
    elif not all(_is_nonempty_text(action) for action in next_actions):
        errors.append("next_actions must contain nonempty text")

    return errors


def summarize_selected_research_artifacts(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> dict[str, Any]:
    data = _load_json(path)
    artifacts = data.get("selected_artifacts", [])
    return {
        "installed_artifact_count": len(artifacts)
        if isinstance(artifacts, list)
        else 0,
        "covered_queue_ranks": data.get("aggregate_results", {}).get(
            "covered_queue_ranks"
        ),
        "rank_1_excluded_by_owner_direction": data.get("aggregate_results", {}).get(
            "rank_1_excluded_by_owner_direction"
        ),
        "capital_authority_present": data.get("aggregate_results", {}).get(
            "capital_authority_present"
        ),
    }
