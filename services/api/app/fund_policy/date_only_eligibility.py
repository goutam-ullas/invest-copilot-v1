"""Fail-closed validation for the date-only research eligibility ceiling."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-date-only-eligibility-ceiling-2026-08-07.json"
CANONICAL_SHA256 = "2859168c2bcf7d26fb91ccbaec6512b6144441bd9034591662342c334a484bab"


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def validate_date_only_eligibility(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "binding", "research_boundary", "calendar_convention", "pit_v4_assessment",
        "strategic_tournament_v2_assessment", "next_required_artifacts", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected:
        raise ValueError("date-only eligibility fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("date-only eligibility content differs")

    binding = payload["binding"]
    if set(binding) != {"path", "sha256", "role"}:
        raise ValueError("date-only eligibility binding differs")
    relative = Path(binding["path"])
    path = repo_root / relative
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or path.is_symlink()
        or repo_root.resolve() not in path.resolve().parents
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
    ):
        raise ValueError("date-only eligibility binding is missing or changed")

    boundary = payload["research_boundary"]
    forbidden = (
        "observation_values_read", "return_values_computed", "database_rows_read",
        "provider_series_values_fetched", "quarantined_results_opened",
    )
    if any(boundary[key] is not False for key in forbidden):
        raise ValueError("date-only eligibility crossed the research boundary")

    calendar = payload["calendar_convention"]
    if (
        calendar["potential_full_common_months_inclusive"] != 182
        or calendar["twelve_month_forward_outcome_upper_bound"] != 171
        or calendar["interpretation"]
        != "calendar_ceiling_only_each_alignment_missingness_FX_or_publication_constraint_can_only_reduce_eligibility"
    ):
        raise ValueError("date-only calendar ceiling differs")

    pit = payload["pit_v4_assessment"]
    if (
        pit["complete_twelve_month_outer_blocks_upper_bound"] != 2
        or pit["minimum_three_outer_blocks_supported"] is not False
        or pit["minimum_additional_full_common_months_before_missingness"] != 9
    ):
        raise ValueError("PIT v4 feasibility disposition differs")

    strategic = payload["strategic_tournament_v2_assessment"]
    if (
        strategic["calendar_ceiling_slack_months"] != 2
        or strategic["nested_84_month_lookback_two_inner_fold_five_outer_fold_design_proven_feasible"] is not False
        or strategic["shortfall_to_approximate_requirement_before_missingness"] != 22
    ):
        raise ValueError("strategic tournament feasibility disposition differs")

    expected_authority = {
        "metadata_ceiling_complete": True,
        "series_level_eligibility_established": False,
        "proxy_extension_authorized": False,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }
    if payload["authority"] != expected_authority:
        raise ValueError("date-only eligibility authority differs")
    return {
        "valid": True,
        "status": "metadata_only_upper_bound",
        "potential_common_months": 182,
        "pit_v4_complete_outer_blocks_upper_bound": 2,
        "strategic_v2_feasible": False,
        "outcome_access_authorized": False,
    }


def load_and_validate_date_only_eligibility(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_date_only_eligibility(json.loads(path.read_text(encoding="utf-8")))
