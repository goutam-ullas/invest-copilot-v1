"""Strict results-blind validator for strategic tournament preregistration v4."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json"
)
CANONICAL_FILE_SHA256 = "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f"

ORDERED_SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)
COMPARATOR_IDS = ("cash_100", "global_equity_100", "equity_nominal_60_40")
FAMILY_IDS = (
    "fixed_policy", "equal_weight", "inverse_volatility", "minimum_variance",
    "equal_risk_contribution", "shrunk_mean_variance",
    "ellipsoidal_robust_mean_variance",
)
EXPECTED_CONFIG_COUNTS = (2, 1, 2, 4, 4, 16, 16)
EXPECTED_OUTER_INTERVALS = [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]]
EXPECTED_BINDINGS = {
    "accepted_calendar_fold_v4_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_authoritative_date_only_fold_generation_and_feasibility_arithmetic",
    ),
    "accepted_calendar_fold_v4_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json",
        "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54",
        "independent_acceptance_limited_to_date_only_fold_authority",
    ),
    "rejected_tournament_v3": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-2026-08-07.json",
        "5b7a3107ef860d66fad6bffdca46462e1a108d0d3c938ee5ae687551190c1a92",
        "rejected_results_blind_predecessor_not_research_authority",
    ),
    "tournament_v3_independent_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-independent-review-2026-08-07.json",
        "8012f7cd3202c6e28d18bf99942525f12be948a4451c51dab7c2639888b03713",
        "binding_v4_remediation_requirements",
    ),
}
EXPECTED_AUTHORITY = {
    "preregistration_candidate_complete": True,
    "source_or_outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "power_simulation_authorized": False,
    "calibration_or_backtest_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "family_hyperparameter_or_winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "universe", "reporting_comparators", "deployable_competition",
    "portfolio_constraints", "estimation_and_execution_contract",
    "common_path_and_cost_accounting", "calendar_and_nested_validation",
    "inner_and_final_hyperparameter_selection", "family_scoring_and_selection",
    "selection_adjusted_reality_check", "holdout_policy",
    "cost_tax_fx_and_risk", "unresolved_gates", "required_next_artifacts",
    "authority",
}

# These digests protect complete authority-defining sections independently of the
# canonical file hash, so an intentional file-hash refresh cannot weaken them.
EXPECTED_SECTION_SHA256 = {
    "research_boundary": "6f23bc4cd600d286feff9b4fad57aff2f066736e8b1ad8016548e95cc690b0d5",
    "universe": "bd6ada66e19ee99ee60f4f9e617b75731d16d66ab9056b58c493297f5dd09c98",
    "reporting_comparators": "c9127acf8d96679bd3dac55e43f8aeccfa35298af29859e0dcb7c7a5831767f2",
    "deployable_competition": "ea266c744447d7adcbac9ca7605aea167dc2069fed4f0c700ff79ae154ba086e",
    "portfolio_constraints": "f474b183799cf8a06cbd301bc20d9b30dcc6f13b24491561037c7e4aa8d71277",
    "estimation_and_execution_contract": "30c414891d502f1157e0682b5d5b6ae770f7a67af19a9bbadbaf31fddbd71282",
    "common_path_and_cost_accounting": "c73baaedbaf8aa00225bfb2298f32269680872fc4235e96710d4d7b908924437",
    "calendar_and_nested_validation": "e0817f6b98278816addaea17104ec4c2245af18af9961c011c0db2e35577ed14",
    "inner_and_final_hyperparameter_selection": "c7754c32708c17d1e136f24ff14d09205f868a56036e734c51a15402021c3f6b",
    "family_scoring_and_selection": "2d0f4379aae449e1459ba43557df285623810a3f8af7a12598783117c67fbe94",
    "selection_adjusted_reality_check": "49e5d6076fba70d053b15c36a8167fb541226c8bdf5234a8d4c45e930cbcfba5",
    "holdout_policy": "99c1eb680740e5894595362f12fa50410817782647b3d1bfb8df6b49835db185",
    "cost_tax_fx_and_risk": "6a4925b68a521d71c9f5bd674b67ecd72d6113386e08a31906827789687d4d45",
    "unresolved_gates": "132f8e9b64cac8536e4295f023dcf39f665d2ce572f90b3479e109e84f5c0072",
    "required_next_artifacts": "dd5ecd8fcd87153b3c04a1904a052beeed76dae0d5c9bf4e6951944b07bd9920",
    "authority": "d3ac423d66dbef40b5931ec4fbdb1871aa9138df5a8499fc527a0b18282ada4a",
}


class StrategicTournamentV4ValidationError(ValueError):
    """Raised when the v4 preregistration fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV4ValidationError(message)


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _sequence(value: Any, name: str) -> Sequence[Any]:
    _require(
        isinstance(value, Sequence) and not isinstance(value, (str, bytes)),
        f"{name} must be an array",
    )
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def _finite(value: Any, path: str = "document") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        _require(math.isfinite(float(value)), f"{path} contains a non-finite number")
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _finite(item, f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _finite(item, f"{path}[{index}]")


def load_canonical_preregistration(*, repo_root: Path = REPOSITORY_ROOT) -> dict[str, Any]:
    path = repo_root / PREREGISTRATION_PATH
    _require(path.is_file(), f"missing canonical preregistration: {path}")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical preregistration byte hash mismatch")
    document = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(document, dict), "canonical preregistration must be an object")
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    root = repo_root.resolve()
    for binding_id, (path, digest, role) in EXPECTED_BINDINGS.items():
        binding = _mapping(bindings.get(binding_id), f"bindings.{binding_id}")
        expected = {"path": path, "sha256": digest, "role": role}
        _require(binding == expected, f"binding {binding_id} changed")
        target = (repo_root / path).resolve()
        _require(target.is_relative_to(root), f"bound file escapes repository: {path}")
        _require(target.is_file() and not target.is_symlink(), f"bound file missing or unsafe: {path}")
        _require(_sha256(target) == digest, f"bound file drift: {binding_id}")


def _configuration_count(grid: Mapping[str, Any]) -> int:
    if not grid:
        return 1
    values = []
    for key in sorted(grid):
        choices = _sequence(grid[key], f"grid.{key}")
        _require(len(choices) > 0, f"grid.{key} is empty")
        values.append(choices)
    return sum(1 for _ in itertools.product(*values))


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    identity = {
        "schema_version": "4.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v4",
        "tournament_version": "v4",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_preregistration_candidate_pending_simulation_calibration_independent_review_and_owner_acceptance",
        "purpose": "freeze_the_strategic_allocation_tournament_method_without_accessing_outcomes_generating_a_registry_selecting_a_winner_or_authorizing_deployment",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)

    for section, digest in EXPECTED_SECTION_SHA256.items():
        _require(_section_sha256(document.get(section)) == digest, f"semantic section changed: {section}")

    comparators = _mapping(document["reporting_comparators"], "reporting comparators")
    _require(tuple(comparators["ordered_comparator_ids"]) == COMPARATOR_IDS, "comparators changed")
    _require(comparators["may_be_selected_as_winner"] is False, "comparator may win")
    _require(comparators["may_be_deployed"] is False, "comparator became deployable")
    _require(comparators["portfolio_constraints_apply"] is False, "comparator role changed")

    competition = _mapping(document["deployable_competition"], "deployable competition")
    _require(tuple(competition["ordered_family_ids"]) == FAMILY_IDS, "family order changed")
    _require(competition["family_count"] == 7, "family count changed")
    specs = _sequence(competition["family_specifications"], "family specifications")
    _require(tuple(item["family_id"] for item in specs) == FAMILY_IDS, "family specifications changed")
    counts = tuple(_configuration_count(_mapping(item["grid"], "family grid")) for item in specs)
    _require(counts == EXPECTED_CONFIG_COUNTS, "configuration grids or counts changed")
    _require(tuple(item["configuration_count"] for item in specs) == counts, "declared counts changed")
    _require(sum(counts) == competition["total_configuration_count"] == 45, "total configuration count changed")
    _require(competition["individual_configurations_are_competitors"] is False, "configuration competition enabled")
    _require(competition["outer_validation_or_holdout_may_select_hyperparameters"] is False, "selection leakage enabled")

    score = _mapping(document["family_scoring_and_selection"], "family scoring")
    _require(score["development_family_score"] == "median_of_five_outer_fold_family_scores", "development score changed")
    _require(score["reporting_comparators_may_affect_rank_or_gate"] is False, "comparators entered selection")
    _require(score["winner_selection_authorized"] is False, "winner selection opened")

    path = _mapping(document["common_path_and_cost_accounting"], "path accounting")
    _require(path["initialization_scope"] == "every_comparator_every_family_every_configuration_and_every_fold", "initialization is asymmetric")
    _require(path["first_transition_cost"] == "included_in_every_scored_path", "initial transition cost omitted")
    _require(path["ranking_cost_bps_one_way"] == 30.0, "ranking cost changed")

    holdout = _mapping(document["holdout_policy"], "holdout policy")
    _require(holdout["policy_name"] == "genuine_sequential_walk_forward_adaptation", "holdout policy changed")
    _require(holdout["prior_holdout_returns_may_change_later_holdout_weights_after_maturity"] is True, "past-only adaptation disabled")
    _require(holdout["unmatured_current_or_future_holdout_returns_may_change_weights"] is False, "holdout lookahead enabled")
    _require(holdout["holdout_scores_or_comparisons_may_change_family_hyperparameters_method_or_gates"] is False, "holdout methodology feedback enabled")
    _require(holdout["holdout_access_authorized"] is False, "holdout access opened")

    reality = _mapping(document["selection_adjusted_reality_check"], "Reality Check")
    _require(reality["method"].startswith("studentized_family_level_White_Reality_Check"), "selection-adjusted method changed")
    _require(reality["replications"] == 10000 and reality["master_seed"] == 20260808, "bootstrap reproducibility changed")
    _require(reality["alpha"] == 0.05, "familywise alpha changed")
    _require("repeats_every_inner_configuration_selection" in reality["nested_replay_rule"], "nested replay removed")
    _require(reality["small_sample_size_and_power_simulation_status"].startswith("unresolved_"), "simulation gate falsely resolved")

    risk = _mapping(document["cost_tax_fx_and_risk"], "cost tax FX and risk")
    _require(risk["primary_one_way_cost_bps"] == 30.0, "primary cost changed")
    _require(risk["costs_apply_symmetrically_to_comparators_and_competitors"] is True, "cost symmetry removed")
    _require(risk["tail_metrics"] == "descriptive_only_never_selection_or_pass_fail_evidence", "tail metrics promoted")
    _require(risk["stress_gates_apply_to_deployable_competitors_only"] is True, "stress scope changed")
    _require(set(risk["deterministic_stress_vectors_and_limits"]) == {"equity_crash", "inflation_shock", "rates_up", "liquidity_shock"}, "stress registry changed")

    _require(document["authority"] == EXPECTED_AUTHORITY, "authority block changed")
    _require(all(value is False for value in document["unresolved_gates"].values()), "unresolved gate falsely opened")


def validate_fold_v4_schedule(document: Mapping[str, Any]) -> dict[str, Any]:
    from app.fund_policy.calendar_fold_contract_v4 import strategic_schedule

    calendar = document["calendar_and_nested_validation"]
    schedule = strategic_schedule(
        n_returns=calendar["history_ceiling_months"],
        effective_lookback=calendar["maximum_lookback_months"],
        inner_folds=calendar["inner_folds_per_outer_fold"],
        inner_validation=calendar["inner_validation_months"],
        outer_folds=calendar["outer_folds"],
        outer_validation=calendar["outer_validation_months"],
        outer_step=calendar["outer_step_months"],
        holdout_return_months=calendar["final_holdout_return_months"],
        inner_label_overlap_purge=calendar["inner_label_overlap_purge_months"],
        inner_publication_gap=calendar["inner_publication_gap_months"],
        inner_post_validation_embargo=calendar["inner_post_validation_embargo_months"],
        outer_label_overlap_purge=calendar["outer_label_overlap_purge_months"],
        outer_publication_gap=calendar["outer_publication_gap_months"],
        outer_post_validation_embargo=calendar["outer_post_validation_embargo_months"],
        pre_holdout_seal=calendar["pre_holdout_seal_months"],
    )
    intervals = [fold["outer_validation_return_interval"] for fold in schedule["folds"]]
    _require(intervals == EXPECTED_OUTER_INTERVALS == calendar["expected_outer_validation_intervals_at_N_182"], "outer schedule changed")
    _require(schedule["champion_freeze_boundary"] == calendar["champion_freeze_boundary_at_N_182"] == 146, "freeze boundary changed")
    _require(schedule["holdout_return_cell_interval"] == calendar["holdout_return_interval_at_N_182"] == [146, 182], "holdout interval changed")
    return schedule


def validate_preregistration(
    document: Mapping[str, Any] | None = None, *, repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    validate_fold_v4_schedule(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical preregistration")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "COMPARATOR_IDS", "FAMILY_IDS", "ORDERED_SLEEVES",
    "PREREGISTRATION_PATH", "StrategicTournamentV4ValidationError",
    "load_canonical_preregistration", "validate_bound_files",
    "validate_fold_v4_schedule", "validate_preregistration",
    "validate_preregistration_semantics",
]
