"""V22 candidate-origination slate validation.

The slate ranks research work from the evidence machine. It cannot admit
candidates, authorize pilots, select risk points, allocate, order, or trade.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from app.fund_policy import v22_idea_registry
from app.fund_policy import v22_mechanism_atlas


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_SLATE_PATH = REPO_ROOT / "docs/fund/v22-candidate-origination-slate-v1-2026-08-19.json"

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_candidate_origination_slate"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SLATE_ID = "v22-slate-2026-08-19-layer1-first"
SLATE_STATUS = "first_v22_process_generated_research_slate_installed"
CURRENT_DECISION = "RESEARCH_QUEUE_ONLY_NO_CANDIDATE_ADMISSION"

SLATE_AUTHORITY = {
    "candidate_origination": True,
    "research_priority_scoring": True,
    "registry_input": True,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

SLATE_POLICY = {
    "process_generated_not_owner_picked": True,
    "owner_sets_constraints_not_candidate_choice": True,
    "high_score_is_research_priority_only": True,
    "slate_must_include_reject_or_defer_candidate": True,
    "selected_research_entry_is_not_candidate_admission": True,
    "capital_authority_requires_separate_owner_decision": True,
}

SCORE_DIMENSIONS = (
    "portfolio_gap_relevance",
    "mechanism_strength",
    "evidence_availability",
    "falsifiability",
    "investability",
    "cost_tax_liquidity_quality",
    "downside_if_wrong",
    "learning_value",
)

LANE_TYPES = {
    "baseline_improvement",
    "diversifier_resilience",
    "return_enhancement",
    "implementation_improvement",
    "scenario_weakness",
    "failure_inversion",
    "reject_retire",
}

REQUIRED_COMPOSITION = {
    "baseline_improvement",
    "diversifier_resilience",
    "return_enhancement",
    "implementation_improvement",
    "reject_retire",
}

VALID_DISPOSITIONS = {
    "SELECT_FOR_RESEARCH",
    "DEFER_AT_ORIGINATION",
    "REJECT_AT_ORIGINATION",
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "slate_id",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "objective",
    "source_lanes",
    "scoring_dimensions",
    "required_slate_composition",
    "candidates",
    "selected_research_entries",
    "rejected_or_deferred_at_origination",
    "aggregate_results",
    "current_decision",
    "next_actions",
}

REQUIRED_INPUT_REFERENCES = {
    "idea_registry_initial",
    "mechanism_atlas_manifest",
    "data_bed_manifest",
    "integrated_quality_regime_map_v1",
    "mechanism_scorecards_v1",
    "mechanism_tests_v1",
}

CANDIDATE_KEYS = {
    "rank",
    "candidate_id",
    "candidate_name",
    "lane",
    "intended_role",
    "mechanism_ids",
    "portfolio_gap",
    "thesis_action_pair",
    "exact_expression_or_research_expression",
    "registry_idea_id",
    "recommended_v22_entry_state",
    "key_blockers",
    "score_breakdown",
    "total_score",
    "disposition",
    "capital_authority",
    "rationale",
}

SELECTED_KEYS = {
    "candidate_id",
    "registry_idea_id",
    "initial_v22_state",
    "required_first_artifact",
    "reason_selected",
}

DEFERRED_KEYS = {"candidate_id", "reason", "reopen_condition"}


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


def _is_text_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        _is_nonempty_text(item) for item in value
    )


def validate_candidate_origination_slate(
    path: Path = DEFAULT_SLATE_PATH,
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
    if data.get("slate_id") != SLATE_ID:
        errors.append(f"slate_id must be {SLATE_ID}")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        errors.append(f"owner_profile_id must be {OWNER_PROFILE_ID}")
    if data.get("status") != SLATE_STATUS:
        errors.append(f"status must be {SLATE_STATUS}")
    if data.get("authority") != SLATE_AUTHORITY:
        errors.append("authority must exactly match V22 slate authority")
    if data.get("policy") != SLATE_POLICY:
        errors.append("policy must exactly match V22 slate policy")
    if data.get("current_decision") != CURRENT_DECISION:
        errors.append(f"current_decision must be {CURRENT_DECISION}")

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

    if not _is_nonempty_text(data.get("objective")):
        errors.append("objective must be nonempty text")

    source_lanes = data.get("source_lanes")
    if not isinstance(source_lanes, list) or not source_lanes:
        errors.append("source_lanes must be a nonempty list")
    elif not all(lane in LANE_TYPES for lane in source_lanes):
        errors.append("source_lanes contain invalid lane")

    if data.get("scoring_dimensions") != list(SCORE_DIMENSIONS):
        errors.append("scoring_dimensions must match V22 slate dimensions")
    if set(data.get("required_slate_composition", [])) != REQUIRED_COMPOSITION:
        errors.append("required_slate_composition mismatch")

    candidates = data.get("candidates")
    if not isinstance(candidates, list) or len(candidates) < 5:
        errors.append("candidates must contain at least five entries")
        candidates = []

    registry_ids = {
        entry["idea_id"]
        for entry in v22_idea_registry.load_idea_registry().get("entries", [])
        if isinstance(entry, dict)
    }
    mechanism_ids = set(v22_mechanism_atlas.MINIMUM_MECHANISMS)
    ranks: list[int] = []
    observed_lanes: set[str] = set()
    observed_candidate_ids: set[str] = set()
    selected_ids: set[str] = set()
    deferred_ids: set[str] = set()
    disposition_counts: dict[str, int] = {}

    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            errors.append(f"candidate_{index} must be a mapping")
            continue
        missing_candidate_keys = sorted(CANDIDATE_KEYS - set(candidate))
        extra_candidate_keys = sorted(set(candidate) - CANDIDATE_KEYS)
        if missing_candidate_keys:
            errors.append(f"candidate_{index} missing keys: {missing_candidate_keys}")
        if extra_candidate_keys:
            errors.append(f"candidate_{index} unexpected keys: {extra_candidate_keys}")

        rank = candidate.get("rank")
        if not isinstance(rank, int) or rank < 1:
            errors.append(f"candidate_{index} rank must be positive integer")
        else:
            ranks.append(rank)

        candidate_id = candidate.get("candidate_id")
        if not _is_nonempty_text(candidate_id):
            errors.append(f"candidate_{index} candidate_id required")
        elif candidate_id in observed_candidate_ids:
            errors.append(f"duplicate_candidate_id:{candidate_id}")
        else:
            observed_candidate_ids.add(str(candidate_id))

        lane = candidate.get("lane")
        if lane not in LANE_TYPES:
            errors.append(f"{candidate_id} invalid lane")
        else:
            observed_lanes.add(str(lane))

        registry_idea_id = candidate.get("registry_idea_id")
        if registry_idea_id not in registry_ids:
            errors.append(f"{candidate_id} registry_idea_id_not_found")

        state = candidate.get("recommended_v22_entry_state")
        if state not in v22_idea_registry.ALL_STATES:
            errors.append(f"{candidate_id} invalid recommended_v22_entry_state")

        candidate_mechanisms = candidate.get("mechanism_ids")
        if not isinstance(candidate_mechanisms, list) or not candidate_mechanisms:
            errors.append(f"{candidate_id} mechanism_ids must be nonempty list")
        elif not set(candidate_mechanisms) <= mechanism_ids:
            errors.append(f"{candidate_id} mechanism_ids contain unknown mechanism")

        score = candidate.get("score_breakdown")
        if not isinstance(score, dict) or set(score) != set(SCORE_DIMENSIONS):
            errors.append(f"{candidate_id} score_breakdown dimensions mismatch")
        else:
            total = 0
            for dimension in SCORE_DIMENSIONS:
                value = score.get(dimension)
                if not isinstance(value, int) or not 0 <= value <= 5:
                    errors.append(f"{candidate_id} invalid score for {dimension}")
                else:
                    total += value
            if not math.isclose(float(candidate.get("total_score", -1)), float(total)):
                errors.append(f"{candidate_id} total_score mismatch")

        disposition = candidate.get("disposition")
        if disposition not in VALID_DISPOSITIONS:
            errors.append(f"{candidate_id} invalid disposition")
        else:
            disposition_counts[str(disposition)] = (
                disposition_counts.get(str(disposition), 0) + 1
            )

        if candidate.get("capital_authority") is not False:
            errors.append(f"{candidate_id} capital_authority must be false")

        for text_key in (
            "candidate_name",
            "intended_role",
            "portfolio_gap",
            "thesis_action_pair",
            "exact_expression_or_research_expression",
            "rationale",
        ):
            if not _is_nonempty_text(candidate.get(text_key)):
                errors.append(f"{candidate_id} {text_key} required")
        if not _is_text_list(candidate.get("key_blockers")):
            errors.append(f"{candidate_id} key_blockers must be nonempty text list")

    if sorted(ranks) != list(range(1, len(candidates) + 1)):
        errors.append("candidate ranks must be sequential")
    totals_by_rank = [
        candidate.get("total_score")
        for candidate in sorted(candidates, key=lambda item: item.get("rank", 999))
        if isinstance(candidate, dict)
    ]
    if any(
        totals_by_rank[index] < totals_by_rank[index + 1]
        for index in range(len(totals_by_rank) - 1)
    ):
        errors.append("candidates must be ranked by nonincreasing total_score")
    if not REQUIRED_COMPOSITION <= observed_lanes:
        errors.append("required slate composition lanes missing")

    selected_entries = data.get("selected_research_entries")
    if not isinstance(selected_entries, list) or not selected_entries:
        errors.append("selected_research_entries must be nonempty list")
        selected_entries = []
    for index, selected in enumerate(selected_entries):
        if not isinstance(selected, dict):
            errors.append(f"selected_{index} must be a mapping")
            continue
        if set(selected) != SELECTED_KEYS:
            errors.append(f"selected_{index} keys mismatch")
        candidate_id = selected.get("candidate_id")
        if candidate_id not in observed_candidate_ids:
            errors.append(f"selected_{index}_candidate_id_not_in_slate")
        else:
            selected_ids.add(str(candidate_id))
        if selected.get("registry_idea_id") not in registry_ids:
            errors.append(f"selected_{index}_registry_idea_id_not_found")
        if selected.get("initial_v22_state") not in v22_idea_registry.ALL_STATES:
            errors.append(f"selected_{index}_initial_v22_state_invalid")
        for text_key in ("required_first_artifact", "reason_selected"):
            if not _is_nonempty_text(selected.get(text_key)):
                errors.append(f"selected_{index}_{text_key}_required")

    rejected_or_deferred = data.get("rejected_or_deferred_at_origination")
    if not isinstance(rejected_or_deferred, list) or not rejected_or_deferred:
        errors.append("rejected_or_deferred_at_origination must be nonempty list")
        rejected_or_deferred = []
    for index, item in enumerate(rejected_or_deferred):
        if not isinstance(item, dict):
            errors.append(f"deferred_{index} must be a mapping")
            continue
        if set(item) != DEFERRED_KEYS:
            errors.append(f"deferred_{index} keys mismatch")
        candidate_id = item.get("candidate_id")
        if candidate_id not in observed_candidate_ids:
            errors.append(f"deferred_{index}_candidate_id_not_in_slate")
        else:
            deferred_ids.add(str(candidate_id))
        for text_key in ("reason", "reopen_condition"):
            if not _is_nonempty_text(item.get(text_key)):
                errors.append(f"deferred_{index}_{text_key}_required")

    if selected_ids & deferred_ids:
        errors.append("candidate cannot be both selected and deferred")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("candidate_count") != len(candidates):
            errors.append("aggregate_results.candidate_count mismatch")
        if aggregate.get("selected_for_research_count") != len(selected_ids):
            errors.append("aggregate_results.selected_for_research_count mismatch")
        if aggregate.get("rejected_or_deferred_count") != len(deferred_ids):
            errors.append("aggregate_results.rejected_or_deferred_count mismatch")
        if aggregate.get("disposition_counts") != disposition_counts:
            errors.append("aggregate_results.disposition_counts mismatch")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")

    next_actions = data.get("next_actions")
    if not _is_text_list(next_actions):
        errors.append("next_actions must be a nonempty text list")

    return errors


def summarize_candidate_origination_slate(
    path: Path = DEFAULT_SLATE_PATH,
) -> dict[str, Any]:
    data = _load_json(path)
    candidates = data.get("candidates", [])
    selected = data.get("selected_research_entries", [])
    deferred = data.get("rejected_or_deferred_at_origination", [])
    return {
        "candidate_count": len(candidates) if isinstance(candidates, list) else 0,
        "selected_for_research_count": len(selected)
        if isinstance(selected, list)
        else 0,
        "rejected_or_deferred_count": len(deferred)
        if isinstance(deferred, list)
        else 0,
        "capital_authority_present": any(
            candidate.get("capital_authority") is not False
            for candidate in candidates
            if isinstance(candidate, dict)
        ),
        "current_decision": data.get("current_decision"),
        "top_candidate": candidates[0]["candidate_id"]
        if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict)
        else None,
    }
