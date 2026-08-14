"""Results-blind validation and numeric primitives for the PIT v3 threshold protocol."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v3-threshold-loss-budget-proposal-2026-08-06.json"
CANONICAL_SHA256 = "fac2fb1c2e34cce3ad1f54c0189e9fd5182a7b3b81b1e1112e3be743fb1a12ca"

HYPOTHESES = (
    "goldilocks_at_12_months",
    "reflation_at_12_months",
    "stagflation_at_12_months",
    "recession_disinflation_at_12_months",
)
LOSS_DIMENSIONS = (
    "broad_commodities",
    "cash",
    "global_equity",
    "gold",
    "inflation_linked_bonds",
    "nominal_government_bonds",
)
LOSS_BUDGETS = {
    "broad_commodities": 0.1,
    "cash": 0.025,
    "global_equity": 0.075,
    "gold": 0.1,
    "inflation_linked_bonds": 0.05,
    "nominal_government_bonds": 0.05,
    "aggregate": 0.05,
}
MINIMUM_EFFECTIVE_CLUSTERS = 58
MINIMUM_AGGREGATE_CLUSTERS = 232

EXPECTED_BINDINGS = {
    "pit_v3_specification": {
        "path": "docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json",
        "file_sha256": "f07cd96ad9f7cfeafd5a66c73e145137a32f2e9cf0e2a2b0214849f07ec76bc8",
        "canonical_content_sha256": "910e74dfec66ffeac6204de440fe0538877a086d2e2dcba0d4c96ff29722f339",
        "role": "normative_results_blind_v3_specification",
    },
    "pit_v3_clean_independent_review": {
        "path": "docs/fund/stage3-pit-preregistration-v3-specification-independent-review-2026-08-06.json",
        "file_sha256": "a24933e5e4dd3338c26a94c91a54441dbfe7ef8b09ba8b011e0527eec2f52ad8",
        "reviewed_specification_file_sha256": "f07cd96ad9f7cfeafd5a66c73e145137a32f2e9cf0e2a2b0214849f07ec76bc8",
        "reviewed_specification_canonical_content_sha256": "910e74dfec66ffeac6204de440fe0538877a086d2e2dcba0d4c96ff29722f339",
        "verdict": "clean_for_owner_review_as_results_blind_specification_candidate_only",
        "role": "normative_clean_review_evidence",
    },
}

EXPECTED_TOP_LEVEL = {
    "schema_version",
    "artifact",
    "protocol_version",
    "as_of_date",
    "owner_profile_id",
    "status",
    "purpose",
    "additive_to_without_mutating",
    "bindings",
    "results_blind_boundary",
    "power_contract",
    "holm_contract",
    "loss_budget_contract",
    "confidence_interval_and_equivalence_contract",
    "abstention_contract",
    "completion_gates",
    "authority",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, (list, tuple)):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT v3 threshold protocol {label} differs")


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def exact_binomial_upper_tail(n: int, k: int, success_probability: float) -> float:
    """Return P[X >= k] for an exact Binomial(n, success_probability)."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("n must be a positive integer")
    if isinstance(k, bool) or not isinstance(k, int) or not 0 <= k <= n:
        raise ValueError("k must be an integer between zero and n")
    probability = _finite_number(success_probability, "success_probability")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("success_probability must be between zero and one")
    return math.fsum(
        math.comb(n, successes)
        * probability**successes
        * (1.0 - probability) ** (n - successes)
        for successes in range(k, n + 1)
    )


def exact_power_floor(
    *,
    null_probability: float = 0.5,
    alternative_probability: float = 0.7,
    alpha: float = 0.0125,
    target_power: float = 0.8,
    minimum_n: int = 5,
    maximum_n: int = 10_000,
) -> dict[str, int | float]:
    """Find the first exact-binomial sample size meeting the frozen power target."""
    p0 = _finite_number(null_probability, "null_probability")
    p1 = _finite_number(alternative_probability, "alternative_probability")
    alpha_value = _finite_number(alpha, "alpha")
    power_target = _finite_number(target_power, "target_power")
    if not 0.0 < p0 < p1 < 1.0 or not 0.0 < alpha_value < 1.0 or not 0.0 < power_target < 1.0:
        raise ValueError("power parameters are out of domain")
    if any(isinstance(value, bool) or not isinstance(value, int) for value in (minimum_n, maximum_n)):
        raise ValueError("sample-size bounds must be integers")
    if minimum_n < 1 or maximum_n < minimum_n:
        raise ValueError("sample-size bounds are invalid")

    for n in range(minimum_n, maximum_n + 1):
        critical = next(
            (
                k
                for k in range(n + 1)
                if exact_binomial_upper_tail(n, k, p0) <= alpha_value
            ),
            None,
        )
        if critical is None:
            continue
        power = exact_binomial_upper_tail(n, critical, p1)
        if power >= power_target:
            return {
                "minimum_effective_clusters": n,
                "critical_positive_clusters": critical,
                "null_tail": exact_binomial_upper_tail(n, critical, p0),
                "power": power,
            }
    raise ValueError("no sample size meets the power target within maximum_n")


def holm_bonferroni(p_values: Mapping[str, float]) -> dict[str, Any]:
    """Apply the frozen four-hypothesis Holm procedure with deterministic ties."""
    if not isinstance(p_values, Mapping) or set(p_values) != set(HYPOTHESES):
        raise ValueError("Holm p-values must contain exactly the four bound hypotheses")
    order_index = {hypothesis: index for index, hypothesis in enumerate(HYPOTHESES)}
    validated = {
        hypothesis: _finite_number(p_values[hypothesis], f"p_value[{hypothesis}]")
        for hypothesis in HYPOTHESES
    }
    if any(not 0.0 <= value <= 1.0 for value in validated.values()):
        raise ValueError("Holm p-values must be between zero and one")
    ordered = sorted(HYPOTHESES, key=lambda item: (validated[item], order_index[item]))

    rejected: dict[str, bool] = {hypothesis: False for hypothesis in HYPOTHESES}
    adjusted: dict[str, float] = {}
    thresholds: dict[str, float] = {}
    running_adjusted = 0.0
    still_rejecting = True
    family_size = len(HYPOTHESES)
    for rank, hypothesis in enumerate(ordered):
        remaining = family_size - rank
        threshold = 0.05 / remaining
        thresholds[hypothesis] = threshold
        running_adjusted = max(running_adjusted, min(1.0, remaining * validated[hypothesis]))
        adjusted[hypothesis] = running_adjusted
        if still_rejecting and validated[hypothesis] <= threshold:
            rejected[hypothesis] = True
        else:
            still_rejecting = False

    return {
        "ordered_hypotheses": ordered,
        "thresholds": thresholds,
        "adjusted_p_values": adjusted,
        "rejected": rejected,
        "all_rejected": all(rejected.values()),
    }


def assess_loss_budget(upper_confidence_bounds: Mapping[str, float]) -> dict[str, Any]:
    """Assess already-computed synthetic or future governed UCBs against all seven budgets."""
    if not isinstance(upper_confidence_bounds, Mapping) or set(upper_confidence_bounds) != set(LOSS_BUDGETS):
        raise ValueError("loss-budget UCBs must contain exactly six dimensions and aggregate")
    values = {
        dimension: _finite_number(upper_confidence_bounds[dimension], f"upper_confidence_bound[{dimension}]")
        for dimension in LOSS_BUDGETS
    }
    passed = {
        dimension: values[dimension] <= LOSS_BUDGETS[dimension]
        for dimension in LOSS_BUDGETS
    }
    return {"passed": passed, "all_passed": all(passed.values())}


def validate_pit_v3_threshold_protocol(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    verify_repository_artifacts: bool = True,
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != EXPECTED_TOP_LEVEL:
        raise ValueError("PIT v3 threshold protocol fields differ from the exact contract")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v3 threshold protocol differs from frozen content")

    _require_exact(
        {key: payload[key] for key in (
            "schema_version",
            "artifact",
            "protocol_version",
            "as_of_date",
            "owner_profile_id",
            "status",
            "purpose",
            "additive_to_without_mutating",
        )},
        {
            "schema_version": "1.0",
            "artifact": "stage3_pit_v3_threshold_loss_budget_proposal",
            "protocol_version": "stage3-pit-v3-threshold-loss-budget:v1",
            "as_of_date": "2026-08-06",
            "owner_profile_id": "pilot_project_owner_personal_fund",
            "status": "results_blind_numeric_protocol_candidate_pending_independent_review_and_owner_acceptance",
            "purpose": "freeze_numeric_power_multiple_testing_and_six_sleeve_economic_loss_gates_before_any_outcome_value_access",
            "additive_to_without_mutating": "docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json",
        },
        "identity contract",
    )
    _require_exact(payload["bindings"], EXPECTED_BINDINGS, "bindings")
    if verify_repository_artifacts:
        root = repo_root.resolve()
        for name, binding in EXPECTED_BINDINGS.items():
            relative = Path(binding["path"])
            candidate = repo_root / relative
            resolved = candidate.resolve()
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or candidate.is_symlink()
                or root not in resolved.parents
                or not candidate.is_file()
                or _sha(candidate) != binding["file_sha256"]
            ):
                raise ValueError(f"PIT v3 threshold protocol binding {name} is missing or changed")

    _require_exact(payload["results_blind_boundary"], {
        "outcome_values_accessed": False,
        "scenario_results_accessed": False,
        "calibration_run": False,
        "database_rows_read": False,
        "database_rows_written": False,
        "parameters_selected_from_results": False,
        "synthetic_inputs_only_for_protocol_tests": True,
    }, "results-blind boundary")
    _require_exact(payload["power_contract"], {
        "test_family": "exactly_four_ordered_primary_scenario_hypotheses_at_12_months",
        "null_cluster_win_probability": 0.5,
        "design_alternative_cluster_win_probability": 0.7,
        "target_power": 0.8,
        "familywise_alpha": 0.05,
        "conservative_planning_alpha_per_hypothesis": 0.0125,
        "power_distribution": "exact_binomial_without_normal_or_asymptotic_approximation",
        "success_definition": "strictly_positive_complete_finite_nonzero_cluster_loss_differential_where_benchmark_loss_minus_candidate_loss_is_positive",
        "minimum_effective_non_tied_clusters_per_hypothesis": 58,
        "critical_positive_clusters_at_minimum_sample": 38,
        "exact_null_tail_at_minimum_sample": 0.0123730179212204,
        "exact_power_at_design_alternative": 0.8139118179380292,
        "largest_insufficient_sample_checked": 57,
        "maximum_power_at_largest_insufficient_sample_under_planning_alpha": 0.7590799907070409,
        "minimum_aggregate_effective_non_tied_clusters": 232,
        "aggregate_rule": "sum_of_the_four_disjoint_hypothesis_effective_cluster_counts_with_each_count_at_least_58",
        "underpowered_rule": "abstain_with_primary_p_value_one_for_any_underpowered_hypothesis_and_abstain_the_whole_protocol",
    }, "power contract")
    _require_exact(payload["holm_contract"]["ordered_hypothesis_ids"], list(HYPOTHESES), "hypothesis order")
    _require_exact(payload["holm_contract"]["rank_thresholds"], [0.0125, 0.016666666666666666, 0.025, 0.05], "Holm thresholds")
    _require_exact(payload["holm_contract"]["step_down_divisors"], [4, 3, 2, 1], "Holm divisors")
    _require_exact(payload["holm_contract"]["partial_family_pass_permitted"], False, "Holm partial-family authority")
    _require_exact(payload["loss_budget_contract"]["ordered_loss_dimensions"], list(LOSS_DIMENSIONS), "loss-dimension order")
    _require_exact(payload["loss_budget_contract"]["dimension_upper_confidence_budgets"], {
        dimension: LOSS_BUDGETS[dimension] for dimension in LOSS_DIMENSIONS
    }, "dimension loss budgets")
    _require_exact(payload["loss_budget_contract"]["aggregate_upper_confidence_budget"], LOSS_BUDGETS["aggregate"], "aggregate loss budget")
    _require_exact(payload["loss_budget_contract"]["dimension_or_aggregate_netting_permitted"], False, "loss netting")
    _require_exact(payload["loss_budget_contract"]["one_leg_or_missing_dimension_fallback_permitted"], False, "loss fallback")
    _require_exact(payload["confidence_interval_and_equivalence_contract"]["interval_family_size"], 7, "interval family size")
    _require_exact(payload["confidence_interval_and_equivalence_contract"]["per_interval_one_sided_alpha"], 0.007142857142857143, "interval alpha")
    _require_exact(payload["confidence_interval_and_equivalence_contract"]["all_seven_intervals_must_pass"], True, "interval pass rule")
    _require_exact(payload["confidence_interval_and_equivalence_contract"]["rounding_before_comparison_permitted"], False, "interval rounding rule")
    _require_exact(payload["completion_gates"], {
        "numeric_protocol_candidate_frozen": True,
        "synthetic_protocol_tests_complete": True,
        "independent_protocol_review_complete": False,
        "owner_protocol_acceptance_complete": False,
        "conforming_v3_execution_implementation_bound": False,
        "PIT_known_by_lineage_complete": False,
        "separate_ex_ante_classifier_complete": False,
        "same_timestamp_FX_or_fixed_reference_policy_complete": False,
        "outcome_access_gate_complete": False,
        "owner_acceptance_pending": True,
    }, "completion gates")
    _require_exact(payload["authority"], {
        "proposal_complete": True,
        "numeric_protocol_admitted": False,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
        "final_holdout_access_authorized": False,
        "factor_admission_authorized": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }, "authority")

    power = exact_power_floor()
    if (
        power["minimum_effective_clusters"] != MINIMUM_EFFECTIVE_CLUSTERS
        or power["critical_positive_clusters"] != 38
    ):
        raise ValueError("PIT v3 threshold protocol power floor does not reproduce")
    return {
        "valid": True,
        "status": "candidate_pending_review_and_owner_acceptance",
        "minimum_effective_clusters_per_hypothesis": MINIMUM_EFFECTIVE_CLUSTERS,
        "minimum_aggregate_effective_clusters": MINIMUM_AGGREGATE_CLUSTERS,
        "hypotheses": 4,
        "loss_dimensions": 6,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v3_threshold_protocol(
    path: Path = DEFAULT_PATH,
    *,
    repo_root: Path = REPO_ROOT,
    verify_repository_artifacts: bool = True,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_pit_v3_threshold_protocol(
        payload,
        repo_root=repo_root,
        verify_repository_artifacts=verify_repository_artifacts,
    )
