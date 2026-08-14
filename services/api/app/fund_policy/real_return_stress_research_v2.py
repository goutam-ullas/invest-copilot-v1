"""Corrected joint uncertainty and optimizer-path stress research, v2."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from . import real_return_stress_research_v1 as v1


BLOCK_LENGTHS = v1.BLOCK_LENGTHS
GRID_DENOMINATOR = 20.0


def _joint_uncertainty(
    candidate_ids: Sequence[str],
    real_matrix: np.ndarray,
    *,
    replications: int,
) -> dict[str, Any]:
    estimands_per_block = len(candidate_ids) * 4 + len(v1.RETURN_DIFFERENCE_PAIRS)
    total_estimands = estimands_per_block * len(BLOCK_LENGTHS)
    tail_probability = v1.ALPHA / (2 * total_estimands)
    candidate_index = {candidate_id: index for index, candidate_id in enumerate(candidate_ids)}
    blocks = []
    for block_length in BLOCK_LENGTHS:
        indices = v1._bootstrap_indices(
            real_matrix.shape[0], block_length, replications, v1.BOOTSTRAP_SEED + block_length
        )
        candidate_metrics = {}
        bootstrapped_returns = {}
        for column, candidate_id in enumerate(candidate_ids):
            boot = v1._bootstrap_metrics(real_matrix[:, column], indices)
            bootstrapped_returns[candidate_id] = boot["annualized_geometric_return"]
            candidate_metrics[candidate_id] = {
                metric: v1._interval(values, tail_probability) for metric, values in boot.items()
            }
        differences = {}
        for left, right in v1.RETURN_DIFFERENCE_PAIRS:
            if left not in candidate_index or right not in candidate_index:
                continue
            differences[f"{left}_minus_{right}"] = v1._interval(
                bootstrapped_returns[left] - bootstrapped_returns[right], tail_probability
            )
        blocks.append(
            {
                "block_length_months": block_length,
                "candidate_intervals": candidate_metrics,
                "paired_real_return_difference_intervals": differences,
            }
        )
    return {
        "status": "post_outcome_eligible_set_joint_bonferroni_block_bootstrap_sensitivity",
        "canonical_ten_candidate_uncertainty_replacement": False,
        "eligible_candidate_count": len(candidate_ids),
        "ineligible_candidate_coverage": False,
        "joint_familywise_confidence_level_across_all_block_lengths": 1 - v1.ALPHA,
        "estimands_per_block_length": estimands_per_block,
        "joint_estimand_count": total_estimands,
        "tail_probability_per_bound": tail_probability,
        "replications_per_block_length": replications,
        "seed": v1.BOOTSTRAP_SEED,
        "blocks": blocks,
    }


def _optimizer_path_stress(
    ledger: Sequence[Mapping[str, Any]], scenarios: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    scenario_paths = {scenario_id: [] for scenario_id in scenarios}
    for entry in ledger:
        units = entry.get("target_units")
        if not isinstance(units, list) or len(units) != len(v1.SLEEVES):
            raise v1.RealReturnStressResearchError("optimizer target units are unavailable")
        weights = np.asarray(units, dtype=np.float64) / GRID_DENOMINATOR
        if np.any(weights < 0) or not np.isclose(weights.sum(), 1.0, atol=1e-12):
            raise v1.RealReturnStressResearchError("optimizer target units are invalid")
        for scenario_id, shock in scenarios.items():
            value = float(
                np.dot(weights, np.asarray([float(shock[sleeve]) for sleeve in v1.SLEEVES]))
            )
            scenario_paths[scenario_id].append((entry["origin"], value))
    summaries = {}
    for scenario_id, path in scenario_paths.items():
        worst_origin, worst_return = min(path, key=lambda item: (item[1], item[0]))
        summaries[scenario_id] = {
            "latest_target_return": path[-1][1],
            "historical_target_path_worst_return": worst_return,
            "historical_target_path_worst_origin": worst_origin,
            "historical_target_path_best_return": max(value for _, value in path),
        }
    worst_scenario, worst_summary = min(
        summaries.items(), key=lambda item: (item[1]["historical_target_path_worst_return"], item[0])
    )
    return {
        "status": "available_exact_optimizer_target_weight_path_fixed_linear_prior_shocks",
        "scenario_summaries": summaries,
        "worst_scenario": worst_scenario,
        "worst_scenario_return": worst_summary["historical_target_path_worst_return"],
        "worst_scenario_origin": worst_summary["historical_target_path_worst_origin"],
        "probability_forecast": False,
        "future_target_forecast": False,
    }


def build_research(
    result_raw: bytes,
    hicp_raw: bytes,
    stress_raw: bytes,
    *,
    bootstrap_replications: int = v1.BOOTSTRAP_REPLICATIONS,
) -> dict[str, Any]:
    output = v1.build_research(
        result_raw,
        hicp_raw,
        stress_raw,
        bootstrap_replications=bootstrap_replications,
    )
    result = json.loads(result_raw)
    stress = json.loads(stress_raw)
    scenarios = stress["stress_contract"]["scenarios"]
    by_id = {candidate["candidate"]: candidate for candidate in result["candidates"]}
    eligible_ids = []
    real_paths = []
    observations = json.loads(hicp_raw)["observations"]
    levels = {
        observation["observation_month"]: float(observation["revised"]["value"])
        for observation in observations
    }
    for candidate in output["candidates"]:
        if not candidate["eligible"]:
            continue
        source = by_id[candidate["candidate_id"]]
        if candidate["candidate_id"].startswith("optimizer_"):
            candidate["named_stress"] = _optimizer_path_stress(
                source["canonical_ledger"], scenarios
            )
        nominal = np.asarray(
            [float(entry["net_return"]) for entry in source["canonical_ledger"]],
            dtype=np.float64,
        )
        inflation = np.asarray(
            [
                levels[entry["origin"][:7]] / levels[v1._previous_month(entry["origin"][:7])] - 1
                for entry in source["canonical_ledger"]
            ],
            dtype=np.float64,
        )
        real_paths.append((1 + nominal) / (1 + inflation) - 1)
        eligible_ids.append(candidate["candidate_id"])
    output["artifact"] = "stage4_real_return_stress_research_v2"
    output["status"] = "corrected_exploratory_real_return_stress_and_joint_uncertainty_research_not_selection"
    output["inflation_method"]["revision_sensitivity_status"] = (
        "lineage_check_only_no_numeric_revision_difference_in_exact_bound_panel"
    )
    output["eligible_set_uncertainty_sensitivity"] = _joint_uncertainty(
        eligible_ids, np.column_stack(real_paths), replications=bootstrap_replications
    )
    output["limitations"] = [
        limitation
        for limitation in output["limitations"]
        if "Optimizer named-stress results remain unavailable" not in limitation
    ]
    output["limitations"].extend(
        [
            "Optimizer shocks summarize retained historical target paths and do not forecast future optimizer targets.",
            "First-release and revised HICP values coincide in this exact panel, so revision sensitivity is a lineage check rather than evidence about nonzero revision risk.",
        ]
    )
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--hicp", type=Path, required=True)
    parser.add_argument("--stress-contract", type=Path, required=True)
    parser.add_argument("--private-output", type=Path, required=True)
    parser.add_argument("--receipt-output", type=Path, required=True)
    args = parser.parse_args()
    output = build_research(
        args.result.read_bytes(), args.hicp.read_bytes(), args.stress_contract.read_bytes()
    )
    research_raw = v1.canonical_bytes(output)
    args.private_output.parent.mkdir(parents=True, exist_ok=True)
    args.private_output.write_bytes(research_raw)
    receipt = v1.build_receipt(research_raw)
    receipt["artifact"] = "stage4_real_return_stress_research_receipt_v2"
    args.receipt_output.write_bytes(v1.canonical_bytes(receipt))


if __name__ == "__main__":
    main()
