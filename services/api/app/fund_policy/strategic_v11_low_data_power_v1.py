"""Results-blind power, stability, and capacity protocol for strategic v11 low-data."""

from __future__ import annotations

import concurrent.futures
import calendar
import hashlib
import json
import math
import os
import resource
import time
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy.strategic_tournament_v11_low_data_review import (
    load_and_validate_strategic_tournament_v11_low_data_review,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
PROTOCOL_PATH = Path(
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-2026-08-08.json"
)
CANONICAL_PROTOCOL_SHA256 = "432e47db8a0e7d3b70344e8df8b391e0e8b12a7a4a1b734c6b7b6a94108d8c02"
FUTURE_REVIEW_PATH = Path(
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json"
)
ACCEPTED_V11_REVIEW_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json"
)
ACCEPTED_V11_REVIEW_SHA256 = "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694"
ROOT_NAMESPACE = "strategic-v11-low-data-power-v1"
N_MONTHS = 148
N_SLEEVES = 6
REPLICATIONS_PER_DGP = 10_000
CALIBRATION_REPLICATIONS = 5_000
EVALUATION_REPLICATIONS = 5_000
MANDATORY_BASE_REPLAYS = 80_000
STABILITY_BASES_PER_DGP = 1_000
STABILITY_PERTURBATIONS = 4
ADDITIONAL_STABILITY_REPLAYS = 32_000
EXPECTED_DGP_IDS = (
    "N1_iid_gaussian_exchangeable",
    "N2_student_t_exchangeable",
    "N3_AR1_exchangeable",
    "N4_common_stochastic_volatility",
    "A1_persistent_mean_hierarchy",
    "A2_heteroskedastic_diversification",
    "A3_differential_AR1",
    "A4_defensive_crisis_mixture",
)
NULL_DGP_IDS = EXPECTED_DGP_IDS[:4]
ALTERNATIVE_DGP_IDS = EXPECTED_DGP_IDS[4:]
PERTURBATION_IDS = (
    "circular_block_3",
    "circular_block_6",
    "circular_block_12",
    "stationary_block_mean_6",
)


class StrategicV11PowerProtocolError(ValueError):
    """Fail-closed protocol or harness error."""


@dataclass(frozen=True)
class ReplaySummary:
    dgp_id: str
    replication_index: int
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    family_scores: tuple[float | None, ...]
    outer_fold_scores: tuple[tuple[float, ...] | None, ...]
    replay_sha256: str | None
    failure: str | None


@dataclass(frozen=True)
class CapacityRecord:
    backend: str
    workers: int
    dgp_id: str
    replication_index: int
    replay_sha256: str | None
    failure: str | None
    wall_time_seconds: float
    peak_rss_bytes_parent: int
    peak_rss_bytes_children: int


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11PowerProtocolError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrategicV11PowerProtocolError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_nonfinite(token: str) -> None:
    raise StrategicV11PowerProtocolError(f"nonfinite JSON number: {token}")


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise StrategicV11PowerProtocolError(f"nonfinite JSON number: {token}")
    return value


def strict_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(
            raw.decode("ascii"), object_pairs_hook=_strict_object,
            parse_constant=_reject_nonfinite, parse_float=_finite_float,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicV11PowerProtocolError("protocol is not strict ASCII JSON") from exc
    _require(isinstance(parsed, dict), "protocol must be an object")
    return parsed


def load_and_validate_protocol(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    path = repo_root / PROTOCOL_PATH
    _require(path.is_file() and not path.is_symlink(), "protocol missing or unsafe")
    _require(_sha256(path) == CANONICAL_PROTOCOL_SHA256, "protocol full-file hash mismatch")
    document = strict_json_loads(path.read_bytes())
    _require(document.get("schema_version") == "1.0", "schema differs")
    _require(document.get("artifact") == "stage4_strategic_v11_low_data_power_protocol_v1", "artifact differs")
    _require(document.get("status") == "results_blind_protocol_frozen_pending_independent_review_and_synthetic_execution_authorization", "status differs")
    binding = document.get("binding", {}).get("accepted_v11_independent_review")
    _require(binding == {
        "path": str(ACCEPTED_V11_REVIEW_PATH),
        "sha256": ACCEPTED_V11_REVIEW_SHA256,
        "role": "accepted_exact_N148_lower_data_synthetic_research_executor_only",
    }, "accepted v11 review binding differs")
    bound = repo_root / ACCEPTED_V11_REVIEW_PATH
    _require(bound.is_file() and not bound.is_symlink(), "accepted v11 review missing or unsafe")
    _require(_sha256(bound) == ACCEPTED_V11_REVIEW_SHA256, "accepted v11 review bytes drifted")
    try:
        load_and_validate_strategic_tournament_v11_low_data_review(repo_root=repo_root)
    except Exception as exc:
        raise StrategicV11PowerProtocolError("accepted v11 review validation failed") from exc

    design = document.get("design", {})
    _require(design.get("ordered_sleeves") == list(v11.ORDERED_SLEEVES), "sleeves differ")
    _require(design.get("families") == list(v11.FAMILY_IDS), "families differ")
    _require(design.get("months") == N_MONTHS, "month count differs")
    _require(design.get("replications_per_DGP") == REPLICATIONS_PER_DGP, "DGP replication floor differs")
    _require(design.get("calibration_replications_per_DGP") == CALIBRATION_REPLICATIONS, "calibration split differs")
    _require(design.get("evaluation_replications_per_DGP") == EVALUATION_REPLICATIONS, "evaluation split differs")
    _require(design.get("mandatory_base_full_executor_replays") == MANDATORY_BASE_REPLAYS, "80,000 replay gate differs")
    _require(design.get("stability_replays_are_additional") is True, "stability replays were netted against base floor")
    _require(design.get("transaction_cost_rate_one_way") == 0.003, "transaction costs differ")
    _require(design.get("full_v11_executor_inside_every_base_and_stability_replay") is True, "full executor requirement differs")
    _require(design.get("surrogates_prohibited") is True, "surrogate prohibition differs")

    dgps = document.get("DGPs")
    _require(isinstance(dgps, list) and [item.get("id") for item in dgps] == list(EXPECTED_DGP_IDS), "DGP registry differs")
    _require([item.get("kind") for item in dgps] == ["null"] * 4 + ["alternative"] * 4, "DGP kinds differ")
    _validate_dgp_parameters(dgps)
    seed = document.get("seed_policy", {})
    _require(seed.get("root_namespace") == ROOT_NAMESPACE, "seed namespace differs")
    _require(seed.get("numpy_generator") == "Generator(PCG64DXSM(unsigned_big_endian_first_16_digest_bytes))", "RNG differs")
    _require(seed.get("seed_or_stream_substitution_prohibited") is True, "seed substitution opened")

    inference = document.get("inference", {})
    _require(inference.get("critical_value") == "maximum across four null DGP empirical quantiles using order statistic rank ceil(0.95*(n+1)) clipped to n", "critical-value rule differs")
    _require(inference.get("invalid_replication_rule") == "invalid counts in denominator, is a nonrejection for power, and is a rejection for size", "invalid rule differs")
    _require(inference.get("cross_DGP_aggregation") == "all_four_null_size_gates_and_all_four_alternative_power_gates_must_pass", "aggregation differs")
    _require(inference.get("minimum_valid_replication_fraction") == 0.99, "validity floor differs")

    stability = document.get("stability", {})
    _require(stability.get("paired_base_replications_per_DGP") == STABILITY_BASES_PER_DGP, "stability base count differs")
    _require(stability.get("perturbations_per_paired_base") == STABILITY_PERTURBATIONS, "perturbation count differs")
    _require(stability.get("additional_full_executor_replays") == ADDITIONAL_STABILITY_REPLAYS, "stability replay count differs")
    _require([item.get("id") for item in stability.get("perturbations", [])] == list(PERTURBATION_IDS), "perturbations differ")
    _require(set(stability.get("metrics", {})) == {
        "all_three_outer_paths_valid_for_every_admissible_family",
        "frozen_family_selection_frequency",
        "final_configuration_selection_frequency_conditional_on_family",
        "family_rank_direction_consistency",
        "single_fold_family_score_contribution_fraction",
        "leave_one_outer_fold_out_same_family",
    }, "stability metrics differ")

    pilot = document.get("capacity_pilot", {})
    _require(pilot.get("status") == "defined_but_not_authorized_or_run", "pilot status differs")
    _require(pilot.get("replications_per_DGP") == 2, "pilot size differs")
    _require(pilot.get("full_replays_per_backend") == 4, "pilot replay count differs")
    _require(pilot.get("forced_restart_after_completed_replays") == 2, "restart boundary differs")
    gates = document.get("gates", {})
    _require(gates == {
        "independent_review_required_before_any_synthetic_execution": True,
        "synthetic_execution_authorized": False,
        "capacity_pilot_run": False,
        "mandatory_80000_base_replays_run": False,
        "additional_32000_stability_replays_run": False,
        "power_or_stability_passed": False,
        "empirical_use_authorized": False,
    }, "gates differ")
    _require(not any(document.get("authority", {}).values()), "authority opened")
    return document


def _validate_dgp_parameters(dgps: Sequence[Mapping[str, Any]]) -> None:
    for item in dgps:
        params = item.get("parameters")
        _require(isinstance(params, Mapping), f"parameters missing: {item.get('id')}")
        for key in ("mu_monthly", "vol_monthly"):
            if key in params:
                _require(len(params[key]) == N_SLEEVES, f"{key} width differs: {item.get('id')}")
        for key in ("correlation_matrix",):
            if key in params:
                matrix = np.asarray(params[key], dtype=np.float64)
                _require(matrix.shape == (N_SLEEVES, N_SLEEVES), f"correlation shape differs: {item.get('id')}")
                _require(np.allclose(matrix, matrix.T) and np.allclose(np.diag(matrix), 1), f"correlation invalid: {item.get('id')}")
                _require(float(np.linalg.eigvalsh(matrix).min()) > 0, f"correlation not positive definite: {item.get('id')}")


def derive_seed(stage: str, dgp_id: str, replication_index: int, perturbation_id: str = "none") -> int:
    _require(stage in {"base", "perturbation", "capacity"}, "seed stage differs")
    _require(dgp_id in EXPECTED_DGP_IDS, "unknown DGP")
    _require(type(replication_index) is int and replication_index >= 0, "replication index invalid")
    material = f"{ROOT_NAMESPACE}|{stage}|{dgp_id}|{replication_index}|{perturbation_id}"
    return int.from_bytes(hashlib.sha256(material.encode("utf-8")).digest()[:16], "big")


def _rng(stage: str, dgp_id: str, replication_index: int, perturbation_id: str = "none") -> np.random.Generator:
    return np.random.Generator(np.random.PCG64DXSM(derive_seed(stage, dgp_id, replication_index, perturbation_id)))


def _equicorrelation(rho: float) -> np.ndarray:
    return np.full((N_SLEEVES, N_SLEEVES), rho, dtype=np.float64) + np.eye(N_SLEEVES) * (1.0 - rho)


def _covariance(vol: Sequence[float], correlation: np.ndarray) -> np.ndarray:
    scale = np.asarray(vol, dtype=np.float64)
    return correlation * np.outer(scale, scale)


def _draw_normal(rng: np.random.Generator, count: int, mu: Sequence[float], covariance: np.ndarray) -> np.ndarray:
    factor = np.linalg.cholesky(np.asarray(covariance, dtype=np.float64))
    draws = rng.standard_normal((count, N_SLEEVES))
    correlated = np.sum(draws[:, :, None] * factor.T[None, :, :], axis=1)
    return np.asarray(mu, dtype=np.float64) + correlated


def dgp_registry(*, repo_root: Path = REPO_ROOT) -> dict[str, Mapping[str, Any]]:
    document = load_and_validate_protocol(repo_root=repo_root)
    return {item["id"]: item for item in document["DGPs"]}


def generate_dgp_matrix(dgp_id: str, replication_index: int, *, stage: str = "base", repo_root: Path = REPO_ROOT) -> np.ndarray:
    spec = dgp_registry(repo_root=repo_root).get(dgp_id)
    _require(spec is not None, "unknown DGP")
    p = spec["parameters"]
    rng = _rng(stage, dgp_id, replication_index)
    if dgp_id in {"N1_iid_gaussian_exchangeable", "A1_persistent_mean_hierarchy", "A2_heteroskedastic_diversification"}:
        corr = _equicorrelation(p["equicorrelation"]) if "equicorrelation" in p else np.asarray(p["correlation_matrix"], dtype=np.float64)
        result = _draw_normal(rng, N_MONTHS, p["mu_monthly"], _covariance(p["vol_monthly"], corr))
    elif dgp_id == "N2_student_t_exchangeable":
        covariance = _covariance(p["vol_monthly"], _equicorrelation(p["equicorrelation"]))
        z = _draw_normal(rng, N_MONTHS, [0.0] * N_SLEEVES, covariance)
        u = rng.chisquare(p["degrees_of_freedom"], size=N_MONTHS)
        result = np.asarray(p["mu_monthly"]) + z * np.sqrt((p["degrees_of_freedom"] - 2.0) / u)[:, None]
    elif dgp_id in {"N3_AR1_exchangeable", "A3_differential_AR1"}:
        phi = np.full(N_SLEEVES, p["phi"], dtype=np.float64) if "phi" in p else np.asarray(p["phi_diagonal"], dtype=np.float64)
        corr = _equicorrelation(p["equicorrelation"])
        sigma = _covariance(p["vol_monthly"], corr)
        innovation = sigma - np.diag(phi) @ sigma @ np.diag(phi)
        _require(float(np.linalg.eigvalsh(innovation).min()) > 0, "AR innovation covariance is not positive definite")
        total = N_MONTHS + p["burn_in_months"]
        values = np.empty((total, N_SLEEVES), dtype=np.float64)
        mu = np.asarray(p["mu_monthly"], dtype=np.float64)
        values[0] = _draw_normal(rng, 1, mu, sigma)[0]
        noise = _draw_normal(rng, total - 1, [0.0] * N_SLEEVES, innovation)
        for index in range(1, total):
            values[index] = mu + phi * (values[index - 1] - mu) + noise[index - 1]
        result = values[-N_MONTHS:]
    elif dgp_id == "N4_common_stochastic_volatility":
        total = N_MONTHS + p["burn_in_months"]
        variance_h = p["sigma_h"] ** 2 / (1.0 - p["rho_h"] ** 2)
        h = np.empty(total, dtype=np.float64)
        h[0] = rng.normal(0.0, math.sqrt(variance_h))
        eta = rng.normal(size=total - 1)
        for index in range(1, total):
            h[index] = p["rho_h"] * h[index - 1] + p["sigma_h"] * eta[index - 1]
        covariance = _covariance(p["vol_monthly"], _equicorrelation(p["equicorrelation"]))
        z = _draw_normal(rng, total, [0.0] * N_SLEEVES, covariance)
        scale = np.exp(h / 2.0 - variance_h / 4.0)
        result = np.asarray(p["mu_monthly"]) + (z * scale[:, None])
        result = result[-N_MONTHS:]
    elif dgp_id == "A4_defensive_crisis_mixture":
        states = rng.random(N_MONTHS) < p["crisis_probability"]
        normal = _draw_normal(rng, N_MONTHS, p["normal_mu_monthly"], _covariance(p["normal_vol_monthly"], _equicorrelation(p["normal_equicorrelation"])))
        crisis = _draw_normal(rng, N_MONTHS, p["crisis_mu_monthly"], _covariance(p["crisis_vol_monthly"], _equicorrelation(p["crisis_equicorrelation"])))
        result = np.where(states[:, None], crisis, normal)
    else:
        raise StrategicV11PowerProtocolError("DGP implementation missing")
    _require(result.shape == (N_MONTHS, N_SLEEVES) and np.isfinite(result).all(), "DGP emitted invalid matrix")
    return np.asarray(result, dtype=np.float64)


def perturb_matrix(matrix: np.ndarray, dgp_id: str, replication_index: int, perturbation_id: str) -> np.ndarray:
    values = np.asarray(matrix, dtype=np.float64)
    _require(values.shape == (N_MONTHS, N_SLEEVES) and np.isfinite(values).all(), "perturbation input invalid")
    _require(perturbation_id in PERTURBATION_IDS, "unknown perturbation")
    rng = _rng("perturbation", dgp_id, replication_index, perturbation_id)
    if perturbation_id.startswith("circular_block_"):
        length = int(perturbation_id.rsplit("_", 1)[1])
        blocks: list[int] = []
        while len(blocks) < N_MONTHS:
            start = int(rng.integers(0, N_MONTHS))
            blocks.extend((start + offset) % N_MONTHS for offset in range(length))
        indices = blocks[:N_MONTHS]
    else:
        indices = [int(rng.integers(0, N_MONTHS))]
        while len(indices) < N_MONTHS:
            if rng.random() < (1.0 / 6.0):
                indices.append(int(rng.integers(0, N_MONTHS)))
            else:
                indices.append((indices[-1] + 1) % N_MONTHS)
    return values[np.asarray(indices, dtype=np.int64)].copy()


def summarize_result(dgp_id: str, replication_index: int, result: Any) -> ReplaySummary:
    family_scores: list[float | None] = []
    fold_scores: list[tuple[float, ...] | None] = []
    for family in v11.FAMILY_IDS:
        item = result.family_results[family]
        family_scores.append(None if item.score is None else float(item.score))
        if not item.valid or len(item.outer_path_ids) != 3:
            fold_scores.append(None)
        else:
            fold_scores.append(tuple(float(v7.certainty_equivalent(result.paths[path_id].net_returns)) for path_id in item.outer_path_ids))
    return ReplaySummary(
        dgp_id, replication_index, bool(result.valid), result.frozen_family_id,
        result.final_configuration_id, tuple(family_scores), tuple(fold_scores),
        v11.complete_replay_digest_v11_low_data(result), result.failure_reason,
    )


def familywise_calibration(calibration: Mapping[str, Sequence[ReplaySummary]]) -> dict[str, Any]:
    _require(set(calibration) == set(NULL_DGP_IDS), "calibration must contain four null DGPs")
    centers: dict[str, list[float]] = {}
    scales: dict[str, list[float]] = {}
    quantiles: dict[str, float] = {}
    for dgp_id in NULL_DGP_IDS:
        records = calibration[dgp_id]
        _require(len(records) == CALIBRATION_REPLICATIONS, "calibration split must be exactly 5,000")
        matrix = np.asarray([[np.nan if score is None else score for score in record.family_scores] for record in records])
        center = np.nanmedian(matrix, axis=0)
        scale = np.maximum(1.4826 * np.nanmedian(np.abs(matrix - center), axis=0), 1e-8)
        _require(np.isfinite(center).all() and np.isfinite(scale).all(), "null calibration contains unestimable family")
        maxima = []
        for record, row in zip(records, matrix, strict=True):
            if not record.valid or np.isnan(row).any():
                maxima.append(math.inf)
            else:
                maxima.append(float(np.max((row - center) / scale)))
        ordered = sorted(maxima)
        rank = min(len(ordered), math.ceil(0.95 * (len(ordered) + 1)))
        centers[dgp_id] = center.tolist()
        scales[dgp_id] = scale.tolist()
        quantiles[dgp_id] = ordered[rank - 1]
    return {"centers": centers, "scales": scales, "per_null_critical_values": quantiles, "critical_value": max(quantiles.values())}


def replication_rejects(record: ReplaySummary, matched_null_id: str, calibration: Mapping[str, Any]) -> bool:
    if not record.valid or any(score is None for score in record.family_scores):
        return record.dgp_id in NULL_DGP_IDS
    center = np.asarray(calibration["centers"][matched_null_id])
    scale = np.asarray(calibration["scales"][matched_null_id])
    statistic = float(np.max((np.asarray(record.family_scores) - center) / scale))
    return statistic > float(calibration["critical_value"])


def _binomial_cdf(k: int, n: int, probability: float) -> float:
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if probability <= 0:
        return 1.0
    if probability >= 1:
        return 0.0
    logs = np.asarray([
        math.lgamma(n + 1) - math.lgamma(index + 1) - math.lgamma(n - index + 1)
        + index * math.log(probability) + (n - index) * math.log1p(-probability)
        for index in range(k + 1)
    ])
    maximum = float(np.max(logs))
    return float(math.exp(maximum) * np.exp(logs - maximum).sum())


def clopper_pearson_one_sided(successes: int, trials: int, *, side: str, confidence: float = 0.95) -> float:
    _require(type(successes) is int and type(trials) is int and 0 <= successes <= trials and trials > 0, "binomial counts invalid")
    _require(side in {"lower", "upper"} and confidence == 0.95, "binomial bound differs")
    alpha = 1.0 - confidence
    if side == "lower":
        if successes == 0:
            return 0.0
        target, k = 1.0 - alpha, successes - 1
    else:
        if successes == trials:
            return 1.0
        target, k = alpha, successes
    low, high = 0.0, 1.0
    for _ in range(64):
        midpoint = (low + high) / 2.0
        cdf = _binomial_cdf(k, trials, midpoint)
        if cdf > target:
            low = midpoint
        else:
            high = midpoint
    return (low + high) / 2.0


def evaluate_inference(
    evaluation: Mapping[str, Sequence[ReplaySummary]], calibration: Mapping[str, Any],
    *, repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    _require(set(evaluation) == set(EXPECTED_DGP_IDS), "evaluation must contain all eight DGPs")
    registry = dgp_registry(repo_root=repo_root)
    results: dict[str, Any] = {}
    for dgp_id in EXPECTED_DGP_IDS:
        records = evaluation[dgp_id]
        _require(len(records) == EVALUATION_REPLICATIONS, "evaluation split must be exactly 5,000")
        matched = dgp_id if dgp_id in NULL_DGP_IDS else registry[dgp_id]["matched_null"]
        rejections = sum(replication_rejects(record, matched, calibration) for record in records)
        valid = sum(record.valid and all(score is not None for score in record.family_scores) for record in records)
        fraction = rejections / EVALUATION_REPLICATIONS
        valid_fraction = valid / EVALUATION_REPLICATIONS
        if dgp_id in NULL_DGP_IDS:
            bound = clopper_pearson_one_sided(rejections, EVALUATION_REPLICATIONS, side="upper")
            passed = fraction <= 0.05 and bound <= 0.06 and valid_fraction >= 0.99
            bound_name = "one_sided_95_percent_upper"
        else:
            bound = clopper_pearson_one_sided(rejections, EVALUATION_REPLICATIONS, side="lower")
            passed = fraction >= 0.80 and bound >= 0.78 and valid_fraction >= 0.99
            bound_name = "one_sided_95_percent_lower"
        results[dgp_id] = {
            "rejections": rejections, "trials": EVALUATION_REPLICATIONS,
            "rejection_fraction": fraction, bound_name: bound,
            "valid_fraction": valid_fraction, "passed": passed,
        }
    return {
        "DGP_results": results,
        "all_null_size_gates_passed": all(results[item]["passed"] for item in NULL_DGP_IDS),
        "all_alternative_power_gates_passed": all(results[item]["passed"] for item in ALTERNATIVE_DGP_IDS),
        "joint_gate_passed": all(item["passed"] for item in results.values()),
        "empirical_authority": False,
    }


def _average_ranks(values: Sequence[float]) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    order = np.argsort(array, kind="mergesort")
    ranks = np.empty(len(array), dtype=np.float64)
    start = 0
    while start < len(array):
        stop = start + 1
        while stop < len(array) and array[order[stop]] == array[order[start]]:
            stop += 1
        ranks[order[start:stop]] = (start + stop - 1) / 2.0
        start = stop
    return ranks


def rank_direction_consistent(base: ReplaySummary, perturbed: ReplaySummary) -> bool:
    if any(score is None for score in base.family_scores + perturbed.family_scores):
        return False
    left, right = _average_ranks(base.family_scores), _average_ranks(perturbed.family_scores)
    if float(np.std(left)) == 0 or float(np.std(right)) == 0:
        return False
    return float(np.corrcoef(left, right)[0, 1]) > 0


def single_fold_contribution_fraction(record: ReplaySummary) -> float:
    fractions: list[float] = []
    for scores in record.outer_fold_scores:
        if scores is None or len(scores) != 3:
            return 1.0
        centered = np.asarray(scores) - float(np.mean(scores))
        denominator = float(np.sum(np.abs(centered)))
        fractions.append(1.0 if denominator == 0 else float(np.max(np.abs(centered)) / denominator))
    return max(fractions, default=1.0)


def leave_one_fold_out_same_family(record: ReplaySummary) -> bool:
    if record.frozen_family_id is None or any(scores is None for scores in record.outer_fold_scores):
        return False
    for omitted in range(3):
        candidates = []
        for rank, (family, scores) in enumerate(zip(v11.FAMILY_IDS, record.outer_fold_scores, strict=True)):
            retained = [score for index, score in enumerate(scores or ()) if index != omitted]
            if len(retained) != 2:
                return False
            candidates.append((-float(np.median(retained)), rank, family))
        if min(candidates)[2] != record.frozen_family_id:
            return False
    return True


def evaluate_stability(
    base: Mapping[str, Sequence[ReplaySummary]],
    perturbed: Mapping[str, Mapping[str, Sequence[ReplaySummary]]],
) -> dict[str, Any]:
    _require(set(base) == set(EXPECTED_DGP_IDS) and set(perturbed) == set(EXPECTED_DGP_IDS), "stability inputs must contain all eight DGPs")
    output: dict[str, Any] = {}
    for dgp_id in EXPECTED_DGP_IDS:
        bases = base[dgp_id]
        _require(len(bases) == STABILITY_BASES_PER_DGP, "stability base count differs")
        groups = perturbed[dgp_id]
        _require(set(groups) == set(PERTURBATION_IDS), "stability perturbation registry differs")
        for records in groups.values():
            _require(len(records) == STABILITY_BASES_PER_DGP, "stability perturbation count differs")
        slots = [record for perturbation_id in PERTURBATION_IDS for record in groups[perturbation_id]]
        valid_slots = [record for record in slots if record.valid and record.frozen_family_id is not None]
        family_counts = {family: sum(record.frozen_family_id == family for record in slots) for family in v11.FAMILY_IDS}
        modal_family = min(v11.FAMILY_IDS, key=lambda family: (-family_counts[family], v11.FAMILY_IDS.index(family)))
        family_frequency = family_counts[modal_family] / len(slots)
        modal_family_slots = [record for record in slots if record.frozen_family_id == modal_family]
        configurations = sorted({record.final_configuration_id for record in modal_family_slots if record.final_configuration_id is not None})
        configuration_counts = {configuration: sum(record.final_configuration_id == configuration for record in modal_family_slots) for configuration in configurations}
        modal_configuration_count = max(configuration_counts.values(), default=0)
        configuration_frequency = 0.0 if not modal_family_slots else modal_configuration_count / len(modal_family_slots)
        consistent = 0
        contribution_maximum = 0.0
        leave_one_all = True
        all_paths = True
        for perturbation_id in PERTURBATION_IDS:
            for baseline, changed in zip(bases, groups[perturbation_id], strict=True):
                consistent += rank_direction_consistent(baseline, changed)
                contribution_maximum = max(contribution_maximum, single_fold_contribution_fraction(changed))
                leave_one_all = leave_one_all and leave_one_fold_out_same_family(changed)
                all_paths = all_paths and all(scores is not None and len(scores) == 3 for scores in changed.outer_fold_scores)
        rank_fraction = consistent / len(slots)
        valid_fraction = len(valid_slots) / len(slots)
        passed = (
            all_paths and family_frequency >= 0.85 and configuration_frequency >= 0.80
            and rank_fraction >= 0.90 and contribution_maximum <= 0.50
            and leave_one_all and valid_fraction >= 0.99
        )
        output[dgp_id] = {
            "modal_family": modal_family,
            "frozen_family_selection_frequency": family_frequency,
            "final_configuration_selection_frequency_conditional_on_family": configuration_frequency,
            "family_rank_direction_consistency": rank_fraction,
            "maximum_single_fold_family_score_contribution_fraction": contribution_maximum,
            "leave_one_outer_fold_out_same_family": leave_one_all,
            "all_three_outer_paths_valid_for_every_admissible_family": all_paths,
            "valid_replication_fraction": valid_fraction,
            "passed": passed,
        }
    return {"DGP_results": output, "joint_gate_passed": all(item["passed"] for item in output.values()), "empirical_authority": False}


def _calendar(dgp_id: str, replication_index: int):
    labels_list = []
    year, month = 2000, 1
    for _ in range(N_MONTHS):
        labels_list.append(date(year, month, calendar.monthrange(year, month)[1]).isoformat())
        month += 1
        if month == 13:
            year += 1
            month = 1
    labels = tuple(labels_list)
    source_hash = hashlib.sha256(f"{ROOT_NAMESPACE}|{dgp_id}|{replication_index}".encode()).hexdigest()
    return v11.authenticate_eligible_calendar(labels, source_kind="results_blind_power_v1", source_artifact_sha256=source_hash)


def execute_one_replay(dgp_id: str, replication_index: int, *, stage: str = "base", perturbation_id: str | None = None, repo_root: Path = REPO_ROOT) -> ReplaySummary:
    matrix = generate_dgp_matrix(dgp_id, replication_index, stage=stage, repo_root=repo_root)
    if perturbation_id is not None:
        matrix = perturb_matrix(matrix, dgp_id, replication_index, perturbation_id)
    result = v11.execute_tournament_synthetic_v11_low_data(matrix, _calendar(dgp_id, replication_index))
    return summarize_result(dgp_id, replication_index, result)


def _validate_future_review_authorization(repo_root: Path) -> dict[str, Any]:
    review_path = repo_root / FUTURE_REVIEW_PATH
    _require(review_path.is_file() and not review_path.is_symlink(), "independent power-protocol review has not authorized synthetic execution")
    review = strict_json_loads(review_path.read_bytes())
    _require(review.get("artifact") == "stage4_strategic_v11_low_data_power_protocol_v1_independent_review", "review identity differs")
    _require(review.get("verdict", {}).get("exact_package_accepted") is True, "exact package not accepted")
    _require(review.get("verdict", {}).get("capacity_pilot_execution_authorized") is True, "capacity pilot not authorized")
    _require(review.get("verdict", {}).get("synthetic_power_execution_authorized") is False, "review improperly opened power execution")
    _require(review.get("severity_counts", {}).get("P0") == 0 and review.get("severity_counts", {}).get("P1") == 0, "blocking review findings remain")
    bindings = review.get("bindings", {})
    for key, relative in {
        "protocol": PROTOCOL_PATH,
        "implementation": Path("services/api/app/fund_policy/strategic_v11_low_data_power_v1.py"),
        "tests": Path("services/api/tests/test_strategic_v11_low_data_power_v1.py"),
    }.items():
        item = bindings.get(key, {})
        _require(item.get("path") == str(relative), f"review binding path differs: {key}")
        target = repo_root / relative
        _require(target.is_file() and not target.is_symlink() and _sha256(target) == item.get("sha256"), f"review binding bytes differ: {key}")
    return review


def capacity_pilot_plan(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    protocol = load_and_validate_protocol(repo_root=repo_root)
    return dict(protocol["capacity_pilot"])


def _rss_bytes(who: int) -> int:
    value = resource.getrusage(who).ru_maxrss
    return int(value if os.uname().sysname == "Darwin" else value * 1024)


def _capacity_worker(payload: tuple[str, int, str, int]) -> CapacityRecord:
    dgp_id, index, backend, workers = payload
    started = time.perf_counter()
    try:
        summary = execute_one_replay(dgp_id, index, stage="capacity")
        digest, failure = summary.replay_sha256, summary.failure
    except Exception as exc:  # bounded pilot must record failures rather than disappear
        digest, failure = None, f"{type(exc).__name__}: {exc}"
    return CapacityRecord(
        backend, workers, dgp_id, index, digest, failure,
        time.perf_counter() - started, _rss_bytes(resource.RUSAGE_SELF),
        _rss_bytes(resource.RUSAGE_CHILDREN),
    )


def _checkpoint_payload(records: Sequence[CapacityRecord]) -> dict[str, Any]:
    ordered = sorted((asdict(record) for record in records), key=lambda item: (item["dgp_id"], item["replication_index"], item["backend"]))
    body = {"schema": "strategic-v11-capacity-checkpoint:v1", "records": ordered}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return {**body, "checkpoint_sha256": hashlib.sha256(raw).hexdigest()}


def run_capacity_pilot(
    checkpoint_path: Path, *, repo_root: Path = REPO_ROOT, resume: bool = False,
) -> dict[str, Any]:
    """Run only after exact independent review; never makes a power/capacity conclusion."""
    load_and_validate_protocol(repo_root=repo_root)
    _validate_future_review_authorization(repo_root)
    _require(not checkpoint_path.is_symlink(), "checkpoint symlink rejected")
    tasks = [(dgp_id, index) for dgp_id in (NULL_DGP_IDS[0], ALTERNATIVE_DGP_IDS[-1]) for index in range(2)]
    records: list[CapacityRecord] = []
    if checkpoint_path.exists():
        _require(resume is True, "existing checkpoint requires explicit restart resume")
        prior = strict_json_loads(checkpoint_path.read_bytes())
        expected = prior.pop("checkpoint_sha256", None)
        rebuilt = _checkpoint_payload(tuple(CapacityRecord(**item) for item in prior.get("records", [])))
        _require(expected == rebuilt["checkpoint_sha256"], "checkpoint digest differs")
        records.extend(CapacityRecord(**item) for item in prior["records"])
    completed = {(record.backend, record.dgp_id, record.replication_index) for record in records}

    def persist() -> None:
        payload = _checkpoint_payload(records)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = checkpoint_path.with_name(f".{checkpoint_path.name}.{os.getpid()}.tmp")
        with temporary.open("x", encoding="ascii") as handle:
            json.dump(payload, handle, sort_keys=True, separators=(",", ":"), allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, checkpoint_path)

    skipped_on_restart = len(completed)
    newly_completed = 0
    for dgp_id, index in tasks:
        if ("serial", dgp_id, index) not in completed:
            records.append(_capacity_worker((dgp_id, index, "serial", 1)))
            persist()
            newly_completed += 1
            if not resume and newly_completed == 2:
                return {
                    "schema": "strategic-v11-capacity-pilot-interrupted:v1",
                    "forced_restart_boundary_reached": True,
                    "completed_before_restart": 2,
                    "checkpoint_sha256": _checkpoint_payload(records)["checkpoint_sha256"],
                    "power_conclusion": None,
                    "capacity_conclusion": None,
                    "extrapolation_authorized": False,
                }
    _require(resume is True, "capacity pilot must cross the frozen restart boundary")
    process_payloads = [(dgp_id, index, "process", 2) for dgp_id, index in tasks if ("process", dgp_id, index) not in completed]
    if process_payloads:
        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as executor:
            for record in executor.map(_capacity_worker, process_payloads, chunksize=1):
                records.append(record)
                persist()
    by_key: dict[tuple[str, int], dict[str, CapacityRecord]] = {}
    for record in records:
        by_key.setdefault((record.dgp_id, record.replication_index), {})[record.backend] = record
    equivalent = all(
        set(pair) == {"serial", "process"}
        and pair["serial"].replay_sha256 == pair["process"].replay_sha256
        and pair["serial"].failure == pair["process"].failure
        for pair in by_key.values()
    ) and len(by_key) == 4
    return {
        "schema": "strategic-v11-capacity-pilot-result:v1",
        "records": [asdict(record) for record in records],
        "serial_parallel_equivalent": equivalent,
        "completed": sum(record.replay_sha256 is not None for record in records),
        "failures": sum(record.failure is not None for record in records),
        "checkpoint_sha256": _checkpoint_payload(records)["checkpoint_sha256"],
        "restart_skipped_completed_indices": skipped_on_restart,
        "forced_restart_observed": skipped_on_restart == 2,
        "peak_RSS_bytes_parent": _rss_bytes(resource.RUSAGE_SELF),
        "peak_RSS_bytes_children": _rss_bytes(resource.RUSAGE_CHILDREN),
        "power_conclusion": None,
        "capacity_conclusion": None,
        "extrapolation_authorized": False,
        "synthetic_power_execution_authorized": False,
    }


__all__ = [
    "ACCEPTED_V11_REVIEW_SHA256", "ADDITIONAL_STABILITY_REPLAYS",
    "ALTERNATIVE_DGP_IDS", "CALIBRATION_REPLICATIONS", "CapacityRecord",
    "CANONICAL_PROTOCOL_SHA256",
    "EVALUATION_REPLICATIONS", "EXPECTED_DGP_IDS", "FUTURE_REVIEW_PATH",
    "MANDATORY_BASE_REPLAYS", "NULL_DGP_IDS", "PERTURBATION_IDS",
    "PROTOCOL_PATH", "REPLICATIONS_PER_DGP", "ReplaySummary",
    "STABILITY_BASES_PER_DGP", "StrategicV11PowerProtocolError",
    "capacity_pilot_plan", "derive_seed", "dgp_registry", "execute_one_replay",
    "clopper_pearson_one_sided", "evaluate_inference", "evaluate_stability",
    "familywise_calibration", "generate_dgp_matrix", "leave_one_fold_out_same_family",
    "load_and_validate_protocol", "perturb_matrix", "rank_direction_consistent",
    "replication_rejects", "run_capacity_pilot", "single_fold_contribution_fraction",
    "strict_json_loads", "summarize_result",
]
