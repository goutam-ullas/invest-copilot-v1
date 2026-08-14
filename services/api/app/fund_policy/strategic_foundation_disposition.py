"""Validate the strategic research-to-policy disposition."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-foundation-disposition-2026-08-08.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if payload.get("artifact") != "stage4_strategic_foundation_disposition":
        raise ValueError("strategic disposition identity differs")
    accepted = payload.get("accepted_foundations", {})
    if set(accepted) != {"five_fold_synthetic_executor", "N148_three_fold_synthetic_executor"}:
        raise ValueError("accepted strategic foundations differ")
    accepted_verdict_keys = {
        "five_fold_synthetic_executor": "v10_exact_package_accepted_as_synthetic_executor_foundation",
        "N148_three_fold_synthetic_executor": "v11_exact_package_accepted_as_lower_data_synthetic_research_executor",
    }
    for foundation, item in accepted.items():
        path = repo_root / item["review"]
        review = json.loads(path.read_text(encoding="ascii"))
        if (
            not path.is_file()
            or path.is_symlink()
            or review.get("verdict", {}).get(accepted_verdict_keys[foundation]) is not True
        ):
            raise ValueError("accepted strategic review binding differs")
    rejected = payload.get("rejected_power_chain", [])
    if len(rejected) != 3 or len(set(rejected)) != 3:
        raise ValueError("rejected power review chain differs")
    for relative in rejected:
        review = json.loads((repo_root / relative).read_text(encoding="ascii"))
        if review.get("verdict", {}).get("capacity_pilot_execution_authorized") is not False:
            raise ValueError("rejected power review does not keep capacity closed")
    disposition = payload.get("disposition", {})
    if disposition != {
        "selection_adjusted_power_program_status": "closed_pending_materially_different_external_methodology_or_engine",
        "capacity_pilot_authorized": False,
        "full_112000_replay_program_authorized": False,
        "empirical_tournament_authorized": False,
        "tournament_role": "shadow_research_only",
        "capital_policy_role": "none",
    }:
        raise ValueError("strategic disposition semantics differ")
    program = payload.get("next_program", {})
    if (
        program.get("name") != "governance_baseline_policy_portfolio"
        or program.get("shadow_tournament_may_change_baseline") is not False
        or program.get("future_change_requires_new_governed_decision") is not True
        or len(program.get("required_components", [])) != 9
    ):
        raise ValueError("governance baseline program differs")
    authority = payload.get("authority", {})
    if not authority or any(authority.values()):
        raise ValueError("strategic disposition opens authority")
    return {
        "valid": True,
        "power_program_closed": True,
        "tournament_role": "shadow_research_only",
        "next_program": "governance_baseline_policy_portfolio",
        "artifact_sha256": _sha(DEFAULT_PATH) if DEFAULT_PATH.is_file() else None,
    }


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate(json.loads(path.read_text(encoding="ascii")))
