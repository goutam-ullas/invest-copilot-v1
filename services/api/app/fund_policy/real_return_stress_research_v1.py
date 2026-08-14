"""Real-return, named-stress, and eligible-set uncertainty research."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np


EXPECTED_RESULT_SHA256 = "a7f54ac4654b706b6685098e07180904be2fa63de3e2ecde57c89272365a68a9"
EXPECTED_HICP_SHA256 = "49019be6dc32dfc69110982cd8016fcbdc194177fda7c6800ce0868a4a6ffb3e"
EXPECTED_STRESS_SHA256 = "f2f6bbcbd35efd9b8a8656c69ae4668321f9e239a09f116cdc5aabdadae8dd19"
BLOCK_LENGTHS = (6, 12, 24)
BOOTSTRAP_REPLICATIONS = 20_000
BOOTSTRAP_SEED = 20260808
ALPHA = 0.05

SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
STATIC_ANCHORS = {
    "static_F1_defensive_25_equity": (0.25, 0.30, 0.15, 0.10, 0.05, 0.15),
    "static_F2_balanced_45_equity": (0.45, 0.20, 0.10, 0.10, 0.05, 0.10),
    "static_F3_growth_65_equity": (0.65, 0.15, 0.05, 0.05, 0.05, 0.05),
    "static_F4_aggressive_80_equity": (0.80, 0.10, 0.00, 0.05, 0.00, 0.05),
    "static_F5_maximum_liquid_growth_100_equity": (1.00, 0.00, 0.00, 0.00, 0.00, 0.00),
}
RETURN_DIFFERENCE_PAIRS = (
    ("static_F2_balanced_45_equity", "static_F1_defensive_25_equity"),
    ("static_F3_growth_65_equity", "static_F2_balanced_45_equity"),
    ("static_F4_aggressive_80_equity", "static_F3_growth_65_equity"),
    ("static_F5_maximum_liquid_growth_100_equity", "static_F4_aggressive_80_equity"),
    ("optimizer_F1_defensive_25_equity", "static_F1_defensive_25_equity"),
    ("optimizer_F2_balanced_45_equity", "static_F2_balanced_45_equity"),
)


class RealReturnStressResearchError(ValueError):
    pass


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, allow_nan=False, ensure_ascii=True, indent=2, sort_keys=True)
        + "\n"
    ).encode("ascii")


def _load_bound(raw: bytes, expected_sha256: str, label: str) -> Mapping[str, Any]:
    if _sha256(raw) != expected_sha256:
        raise RealReturnStressResearchError(f"{label} identity differs")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RealReturnStressResearchError(f"{label} is invalid JSON") from exc
    if not isinstance(value, Mapping):
        raise RealReturnStressResearchError(f"{label} schema differs")
    return value


def _previous_month(month: str) -> str:
    year, number = map(int, month.split("-"))
    if number == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{number - 1:02d}"


def _metrics(returns: np.ndarray) -> dict[str, float | int]:
    if returns.ndim != 1 or len(returns) < 2 or not np.isfinite(returns).all() or not (returns > -1).all():
        raise RealReturnStressResearchError("real return path is invalid")
    factors = 1 + returns
    wealth = np.cumprod(factors)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], wealth)))
    drawdowns = np.concatenate(([1.0], wealth)) / peaks - 1
    tail_count = max(1, math.ceil(0.05 * len(returns)))
    return {
        "annualized_geometric_return": float(np.expm1(np.log(factors).mean() * 12)),
        "annualized_volatility": float(np.std(returns, ddof=1) * math.sqrt(12)),
        "maximum_drawdown": float(min(0.0, drawdowns.min())),
        "expected_shortfall_5pct": float(-np.sort(returns)[:tail_count].mean()),
        "months": int(len(returns)),
    }


def _bootstrap_indices(length: int, block_length: int, replications: int, seed: int) -> np.ndarray:
    rng = np.random.Generator(np.random.PCG64(seed))
    indices = np.empty((replications, length), dtype=np.int64)
    restart_probability = 1.0 / block_length
    for replication in range(replications):
        current = int(rng.integers(0, length))
        for position in range(length):
            if position and rng.random() < restart_probability:
                current = int(rng.integers(0, length))
            indices[replication, position] = current
            current = (current + 1) % length
    return indices


def _bootstrap_metrics(matrix: np.ndarray, indices: np.ndarray) -> dict[str, np.ndarray]:
    sampled = matrix[indices]
    factors = 1 + sampled
    geometric = np.expm1(np.log(factors).mean(axis=1) * 12)
    volatility = sampled.std(axis=1, ddof=1) * math.sqrt(12)
    wealth = np.cumprod(factors, axis=1)
    wealth_with_origin = np.concatenate((np.ones((len(sampled), 1)), wealth), axis=1)
    drawdown = np.min(wealth_with_origin / np.maximum.accumulate(wealth_with_origin, axis=1) - 1, axis=1)
    tail_count = max(1, math.ceil(0.05 * sampled.shape[1]))
    expected_shortfall = -np.partition(sampled, tail_count - 1, axis=1)[:, :tail_count].mean(axis=1)
    return {
        "annualized_geometric_return": geometric,
        "annualized_volatility": volatility,
        "maximum_drawdown": drawdown,
        "expected_shortfall_5pct": expected_shortfall,
    }


def _interval(values: np.ndarray, tail_probability: float) -> dict[str, float]:
    return {
        "lower": float(np.quantile(values, tail_probability, method="linear")),
        "upper": float(np.quantile(values, 1 - tail_probability, method="linear")),
    }


def _uncertainty(
    candidate_ids: Sequence[str],
    real_matrix: np.ndarray,
    *,
    replications: int,
) -> dict[str, Any]:
    estimand_count = len(candidate_ids) * 4 + len(RETURN_DIFFERENCE_PAIRS)
    tail_probability = ALPHA / (2 * estimand_count)
    candidate_index = {candidate_id: index for index, candidate_id in enumerate(candidate_ids)}
    blocks = []
    for block_length in BLOCK_LENGTHS:
        indices = _bootstrap_indices(
            real_matrix.shape[0], block_length, replications, BOOTSTRAP_SEED + block_length
        )
        candidate_metrics = {}
        bootstrapped_returns = {}
        for column, candidate_id in enumerate(candidate_ids):
            boot = _bootstrap_metrics(real_matrix[:, column], indices)
            bootstrapped_returns[candidate_id] = boot["annualized_geometric_return"]
            candidate_metrics[candidate_id] = {
                metric: _interval(values, tail_probability) for metric, values in boot.items()
            }
        differences = {}
        for left, right in RETURN_DIFFERENCE_PAIRS:
            if left not in candidate_index or right not in candidate_index:
                continue
            difference_id = f"{left}_minus_{right}"
            differences[difference_id] = _interval(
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
        "status": "post_outcome_eligible_set_bonferroni_block_bootstrap_sensitivity",
        "canonical_ten_candidate_uncertainty_replacement": False,
        "eligible_candidate_count": len(candidate_ids),
        "ineligible_candidate_coverage": False,
        "familywise_confidence_level": 1 - ALPHA,
        "estimand_count": estimand_count,
        "tail_probability_per_bound": tail_probability,
        "replications_per_block_length": replications,
        "seed": BOOTSTRAP_SEED,
        "blocks": blocks,
    }


def build_research(
    result_raw: bytes,
    hicp_raw: bytes,
    stress_raw: bytes,
    *,
    bootstrap_replications: int = BOOTSTRAP_REPLICATIONS,
) -> dict[str, Any]:
    result = _load_bound(result_raw, EXPECTED_RESULT_SHA256, "verified result")
    hicp = _load_bound(hicp_raw, EXPECTED_HICP_SHA256, "HICP panel")
    stress = _load_bound(stress_raw, EXPECTED_STRESS_SHA256, "stress contract")
    if result.get("winner") is not None or len(result.get("candidates", ())) != 10:
        raise RealReturnStressResearchError("verified result selection state differs")
    observations = hicp.get("observations")
    if not isinstance(observations, list) or len(observations) != 129:
        raise RealReturnStressResearchError("HICP panel coverage differs")
    levels = {
        observation["observation_month"]: {
            release: float(observation[release]["value"]) for release in ("first_release", "revised")
        }
        for observation in observations
    }
    scenarios = stress.get("stress_contract", {}).get("scenarios")
    if not isinstance(scenarios, Mapping) or set(scenarios) != {
        "global_equity_crash", "inflation_rate_shock", "stagflation", "liquidity_crisis"
    }:
        raise RealReturnStressResearchError("named stress set differs")

    candidate_output = []
    eligible_ids = []
    eligible_real_paths = []
    common_origins = None
    for candidate in result["candidates"]:
        candidate_id = candidate["candidate"]
        if candidate.get("eligible") is not True:
            candidate_output.append(
                {
                    "candidate_id": candidate_id,
                    "eligible": False,
                    "failure_reason": candidate.get("failure_reason"),
                    "real_return_metrics": None,
                    "named_stress": {"status": "unavailable_ineligible_candidate"},
                }
            )
            continue
        ledger = candidate.get("canonical_ledger")
        if not isinstance(ledger, list) or len(ledger) != 122:
            raise RealReturnStressResearchError("eligible candidate ledger coverage differs")
        origins = [row["origin"] for row in ledger]
        if common_origins is None:
            common_origins = origins
        elif origins != common_origins:
            raise RealReturnStressResearchError("eligible candidate origin alignment differs")
        nominal = np.asarray([float(row["net_return"]) for row in ledger], dtype=np.float64)
        real_paths = {}
        inflation_paths = {}
        for release in ("revised", "first_release"):
            inflation = np.asarray(
                [
                    levels[origin[:7]][release] / levels[_previous_month(origin[:7])][release] - 1
                    for origin in origins
                ],
                dtype=np.float64,
            )
            inflation_paths[release] = inflation
            real_paths[release] = (1 + nominal) / (1 + inflation) - 1
        revised_metrics = _metrics(real_paths["revised"])
        first_release_metrics = _metrics(real_paths["first_release"])
        inflation_metrics = _metrics(inflation_paths["revised"])
        row: dict[str, Any] = {
            "candidate_id": candidate_id,
            "eligible": True,
            "period": {"first_origin": origins[0], "last_origin": origins[-1], "months": len(origins)},
            "real_return_metrics": {
                "primary_revised_hicp": revised_metrics,
                "first_release_hicp_sensitivity": first_release_metrics,
                "first_release_minus_revised_annualized_real_return": (
                    first_release_metrics["annualized_geometric_return"]
                    - revised_metrics["annualized_geometric_return"]
                ),
                "revised_hicp_annualized_inflation": inflation_metrics["annualized_geometric_return"],
            },
        }
        if candidate_id in STATIC_ANCHORS:
            weights = np.asarray(STATIC_ANCHORS[candidate_id], dtype=np.float64)
            losses = {
                scenario_id: float(
                    np.dot(weights, np.asarray([float(shock[sleeve]) for sleeve in SLEEVES]))
                )
                for scenario_id, shock in scenarios.items()
            }
            row["named_stress"] = {
                "status": "available_fixed_linear_prior_shocks",
                "scenario_returns": losses,
                "worst_scenario": min(losses, key=losses.get),
                "worst_scenario_return": min(losses.values()),
                "probability_forecast": False,
            }
        else:
            row["named_stress"] = {
                "status": "unavailable_full_optimizer_sleeve_weight_path_not_retained",
                "matching_static_anchor_substitution_permitted": False,
            }
        candidate_output.append(row)
        eligible_ids.append(candidate_id)
        eligible_real_paths.append(real_paths["revised"])

    real_matrix = np.column_stack(eligible_real_paths)
    uncertainty = _uncertainty(
        eligible_ids, real_matrix, replications=bootstrap_replications
    )
    return {
        "schema_version": "1.0",
        "artifact": "stage4_real_return_stress_research_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "exploratory_real_return_stress_and_uncertainty_research_not_selection",
        "bindings": {
            "verified_result_sha256": EXPECTED_RESULT_SHA256,
            "hicp_panel_sha256": EXPECTED_HICP_SHA256,
            "stress_contract_sha256": EXPECTED_STRESS_SHA256,
        },
        "inflation_method": {
            "primary": "current_revised_Netherlands_HICP",
            "sensitivity": "first_release_Netherlands_HICP",
            "formula": "(1+monthly_net_nominal_return)/(1+monthly_HICP_return)-1",
        },
        "candidates": candidate_output,
        "eligible_set_uncertainty_sensitivity": uncertainty,
        "canonical_ten_candidate_uncertainty": result.get("nominal_uncertainty"),
        "limitations": [
            "This is post-outcome exploratory sensitivity research, not a results-blind policy-grade preregistration.",
            "The eligible-set bootstrap does not replace the unavailable canonical ten-candidate uncertainty set.",
            "Named shocks are fixed linear governance screens, not calibrated probabilities or forecasts.",
            "Optimizer named-stress results remain unavailable because full sleeve-weight paths were not retained.",
            "The 122-month product-proxy period still has limited historical regime coverage.",
            "Failure probability, decade-scale persistence, and prospective validation remain unresolved.",
        ],
        "authority": {
            "real_return_stress_uncertainty_research": True,
            "ranking_or_winner_selection_authorized": False,
            "policy_or_mandate_conclusion_authorized": False,
            "allocation_or_deployment_authorized": False,
            "capital_orders_or_trades_authorized": False,
        },
    }


def build_receipt(research_raw: bytes) -> dict[str, Any]:
    research = json.loads(research_raw)
    candidates = research["candidates"]
    return {
        "schema_version": "1.0",
        "artifact": "stage4_real_return_stress_research_receipt_v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": research["owner_profile_id"],
        "private_research_sha256": _sha256(research_raw),
        "candidate_counts": {
            "total": len(candidates),
            "eligible": sum(candidate["eligible"] for candidate in candidates),
            "ineligible": sum(not candidate["eligible"] for candidate in candidates),
            "static_named_stress_available": sum(
                candidate["named_stress"]["status"] == "available_fixed_linear_prior_shocks"
                for candidate in candidates
            ),
        },
        "status": research["status"],
        "limitations_preserved": len(research["limitations"]),
        "authority": research["authority"],
    }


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
    research_raw = canonical_bytes(output)
    args.private_output.parent.mkdir(parents=True, exist_ok=True)
    args.private_output.write_bytes(research_raw)
    args.receipt_output.write_bytes(canonical_bytes(build_receipt(research_raw)))


if __name__ == "__main__":
    main()
