"""Strict results-blind validator and generated schedules for tournament v5."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v5-2026-08-08.json")
CANONICAL_FILE_SHA256 = "66463eecff4d41d2194e06c5cee8a72d14edefce9e925703433bad3874c7c436"
EXPECTED_BINDINGS = {
    "accepted_fold_v4": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_schedule_authority"),
    "accepted_fold_v4_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json", "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54", "independent_acceptance_of_date_only_scope"),
    "rejected_tournament_v4": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json", "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f", "rejected_predecessor_not_methodology_authority"),
    "tournament_v4_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v4-independent-review-2026-08-08.json", "1e4469b14818b8575ba50d151e490518bf89799dedb88004002c1d54ee520e73", "binding_v5_remediation_requirements"),
    "power_framework_review": ("docs/fund/stage4-strategic-selection-power-framework-independent-review-2026-08-08.json", "77170533d16729d5a2dd6aec742cec8a97a97fabc71a761dd926125ebe04c935", "binding_shared_executor_and_future_bootstrap_replay_requirements"),
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date", "owner_profile_id",
    "status", "purpose", "bindings", "research_boundary", "universe_and_constraints",
    "seven_family_registry", "mathematical_programs", "deterministic_numerics",
    "path_accounting", "generated_calendars", "selection_and_executor",
    "stress_application", "holdout_policy", "inference", "unresolved_gates",
    "bundle_closure", "authority",
}
EXPECTED_SECTION_SHA256 = {
    "research_boundary": "ce4074e9ac4ed8d10dc6e990e78d2304808800a4f551a2b9a95138c6ab7a80ab",
    "universe_and_constraints": "9bbbe06404180e4db30f0859993e02a56e6cbaf98a1a13b9cd11ac816ee2e173",
    "seven_family_registry": "7217882bb0223a3c689a876a72b4995766baacbc31259a0e0f8be46576683da3",
    "mathematical_programs": "df5b2f6c50e90d0cea53945aad186d3a5b732a988761547530d83a9726fded3c",
    "deterministic_numerics": "a03dcc108d132d105a2c75e022f5e9d888d2ffabbbfaceded21996328f01dfe4",
    "path_accounting": "6bfc91aabc204f42de0b4071a797a56d100650f7fd25926c415a1e6999c67db1",
    "generated_calendars": "015fc014b8457da9366bf82baaa963d7fe44be50d078f4575f1d31074846824b",
    "selection_and_executor": "2ecc1b184ffda7a494e981b6e0f1345f656d3e8b1a91d2b1950b9923bbf40587",
    "stress_application": "0cdc125a5069710ee81b819c4640118557e6428b18b7a6f0a387eb879b3ce034",
    "holdout_policy": "d0c28943d66153d9579b2a48eb6b60a316f1e306b86c33619472192bdb38d68a",
    "inference": "eb9783fe787d611b13c8c781c08aec078cad06de50e47bae7e2e23d6f3f97ab0",
    "unresolved_gates": "ec62a944357aff0f9a1ce0e9072598dd50e0898a7a9e53cbc27075a84e3e2ee9",
    "bundle_closure": "82403bb4f8c854eef1df3b2d16e79e7b6df5a0e4bd39c4b7f79db158de6f3561",
    "authority": "3f29522dfba5c2e11ca8833ec6f2277fb127519be6b3fd9215f7bb0ea2b2a640",
}


class StrategicTournamentV5ValidationError(ValueError):
    """Raised when the v5 contract fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV5ValidationError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _sequence(value: Any, name: str) -> Sequence[Any]:
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes)), f"{name} must be an array")
    return value


def _finite(value: Any, path: str = "document") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        _require(math.isfinite(float(value)), f"{path} contains nonfinite number")
    elif isinstance(value, Mapping):
        for key, child in value.items():
            _finite(child, f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, child in enumerate(value):
            _finite(child, f"{path}[{index}]")


def load_canonical_preregistration(*, repo_root: Path = REPOSITORY_ROOT) -> dict[str, Any]:
    path = repo_root / PREREGISTRATION_PATH
    _require(path.is_file() and not path.is_symlink(), "canonical v5 artifact missing or unsafe")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical v5 byte hash mismatch")
    document = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(document, dict), "canonical v5 artifact must be object")
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    root = repo_root.resolve()
    for binding_id, (path, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": path, "sha256": digest, "role": role}
        _require(bindings[binding_id] == expected, f"binding changed: {binding_id}")
        target = (repo_root / path).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"unsafe binding: {binding_id}")
        _require(_sha256(target) == digest, f"bound file drift: {binding_id}")


def generated_schedules(document: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    from app.fund_policy.calendar_fold_contract_v4 import strategic_schedule

    calendars = _mapping(document["generated_calendars"], "generated calendars")
    outer = strategic_schedule(**dict(_mapping(calendars["outer_parameters"], "outer parameters")))
    final = strategic_schedule(**dict(_mapping(calendars["final_selection_parameters"], "final parameters")))
    _require([fold["outer_validation_return_interval"] for fold in outer["folds"]] == calendars["expected_outer_validation_intervals"], "generated outer schedule changed")
    _require([fold["outer_validation_return_interval"] for fold in final["folds"]] == calendars["expected_final_validation_intervals"], "generated final schedule changed")
    _require(outer["champion_freeze_boundary"] == final["champion_freeze_boundary"] == calendars["champion_freeze_boundary"], "freeze boundary changed")
    _require(outer["holdout_return_cell_interval"] == final["holdout_return_cell_interval"] == calendars["holdout_return_interval"], "holdout changed")
    return outer, final


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    from app.fund_policy.strategic_tournament_kernel import (
        FAMILY_IDS, FIXED_POLICIES, ORDERED_SLEEVES, REQUIRED_NUMPY_VERSION,
        configuration_registry,
    )

    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    identity = {
        "schema_version": "5.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v5",
        "tournament_version": "v5", "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_executable_synthetic_candidate_pending_independent_review_power_calibration_and_owner_acceptance",
        "purpose": "freeze_one_shared_seven_family_synthetic_execution_procedure_without_real_outcomes_registry_calibration_winner_allocation_orders_or_trades",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)
    for section, digest in EXPECTED_SECTION_SHA256.items():
        _require(_section_hash(document.get(section)) == digest, f"semantic section changed: {section}")

    universe = document["universe_and_constraints"]
    _require(tuple(universe["ordered_sleeves"]) == ORDERED_SLEEVES, "sleeve order changed")
    registry = document["seven_family_registry"]
    _require(tuple(registry["ordered_family_ids"]) == FAMILY_IDS, "family order changed")
    _require(registry["configuration_counts"] == [2, 2, 4, 4, 1, 16, 16], "family counts changed")
    configs = configuration_registry()
    _require(len(configs) == registry["total_configurations"] == 45, "configuration total changed")
    counts = [sum(item.family_id == family for item in configs) for family in FAMILY_IDS]
    _require(counts == registry["configuration_counts"], "kernel registry differs from contract")
    _require(all(list(FIXED_POLICIES[key]) == registry["fixed_policy_weights_in_sleeve_order"][key] for key in FIXED_POLICIES), "fixed policy weights drifted")

    numerics = document["deterministic_numerics"]
    _require(numerics["required_exact_version"] == REQUIRED_NUMPY_VERSION == "2.1.3", "dependency contract changed")
    _require(numerics["failure"] == "configuration_path_invalid_no_fallback_no_manual_repair", "failure fallback enabled")
    _require(document["generated_calendars"]["manual_fold_or_final_schedule_permitted"] is False, "manual schedule enabled")
    generated_schedules(document)

    holdout = document["holdout_policy"]
    _require(holdout["quarterly_anchor_indices"] == list(range(146, 182, 3)), "holdout anchors changed")
    _require(holdout["real_holdout_access_authorized"] is False, "real holdout opened")
    _require(holdout["unmatured_current_or_future_returns_permitted"] is False, "holdout lookahead enabled")
    _require(document["inference"]["RC_or_SPA_executable_in_this_bundle"] is False, "unreviewed inference enabled")
    _require(document["inference"]["p_value_or_power_claim_authorized"] is False, "inference claims enabled")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely passed")
    authority = document["authority"]
    _require(authority["synthetic_kernel_testing_authorized"] is True, "synthetic testing unexpectedly disabled")
    _require(all(value is False for key, value in authority.items() if key != "synthetic_kernel_testing_authorized"), "operational authority opened")


def validate_preregistration(
    document: Mapping[str, Any] | None = None, *, repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical v5 artifact")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "PREREGISTRATION_PATH", "StrategicTournamentV5ValidationError",
    "generated_schedules", "load_canonical_preregistration", "validate_bound_files",
    "validate_preregistration", "validate_preregistration_semantics",
]
