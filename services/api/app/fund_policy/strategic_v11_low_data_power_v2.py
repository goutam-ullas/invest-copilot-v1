"""Authenticated results-blind v2 power protocol for accepted strategic v11 low-data."""

from __future__ import annotations

import calendar
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import os
import resource
import time
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_tournament_kernel_v7 as v7
from app.fund_policy.strategic_v11_low_data_power_v1_review import (
    load_and_validate_strategic_v11_low_data_power_review,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
PROTOCOL_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-2026-08-08.json")
CANONICAL_PROTOCOL_SHA256 = "523189d219a09f57025cb52269993c2cc35a612b8bdea03d3a97f3aeea75ffb3"
V1_REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json")
V1_REVIEW_SHA256 = "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500"
V1_REVIEW_VALIDATOR_PATH = Path("services/api/app/fund_policy/strategic_v11_low_data_power_v1_review.py")
V1_REVIEW_VALIDATOR_SHA256 = "9b1dfb8486bd84843f0208b7aa83c9c98a1e007dc7e0d30ece399c7c1090ad91"
V11_KERNEL_PATH = Path("services/api/app/fund_policy/strategic_tournament_kernel_v11_low_data.py")
V11_KERNEL_SHA256 = "55e1b653aef5623f095e078f8298f7a788682013b2636520bb854afb0df0791b"
FUTURE_REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json")
FUTURE_REVIEW_VALIDATOR_PATH = Path("services/api/app/fund_policy/strategic_v11_low_data_power_v2_review.py")
REVIEW_SHA_ENV = "FUND_STRATEGIC_V11_POWER_V2_REVIEW_SHA256"
REVIEW_VALIDATOR_SHA_ENV = "FUND_STRATEGIC_V11_POWER_V2_REVIEW_VALIDATOR_SHA256"
ROOT_SEED_DOMAIN = "strategic-v11-power-v2-seed"
N_MONTHS = 148
CALIBRATION_RANGE = range(0, 5_000)
EVALUATION_RANGE = range(5_000, 10_000)
STABILITY_RANGE = range(0, 1_000)
MANDATORY_BASE_REPLAYS = 80_000
ADDITIONAL_STABILITY_REPLAYS = 32_000
NULL_DGP_IDS = (
    "N1_mean_tilt_zero", "N2_volatility_dispersion_zero",
    "N3_correlation_contrast_zero", "N4_crisis_mixture_zero",
)
ALTERNATIVE_DGP_IDS = (
    "A1_mean_tilt_minimum", "A2_volatility_dispersion_minimum",
    "A3_correlation_contrast_minimum", "A4_crisis_mixture_minimum",
)
ALL_DGP_IDS = NULL_DGP_IDS + ALTERNATIVE_DGP_IDS
PERTURBATION_IDS = (
    "circular_block_3", "circular_block_6", "circular_block_12",
    "stationary_block_mean_6",
)
SUMMARY_SCHEMA = "strategic-v11-power-v2-summary:v1"
IDENTITY_SCHEMA = "strategic-v11-power-v2-replay-identity:v1"
PHASES = {"calibration", "evaluation", "stability_base", "stability_perturbation", "capacity"}
EXPECTED_ORACLE_DIGESTS = {
    "A1_mean_tilt_minimum": "ad10b291d3ec309f14ccbb655e1a66416627b4837569b15060a98cf361c55ff1",
    "A2_volatility_dispersion_minimum": "e378c0c5d8aac7a72991c9b6da7cc8e4d763831a59ea86b58015c52f63d41dc1",
    "A3_correlation_contrast_minimum": "ccc5a8494236d764b66e467d806658eb691a3ab8ecf70dd2561dc493a665020a",
    "A4_crisis_mixture_minimum": "ed5709ed72842e8f2ba3f79cf274d6e72bc4090e3cc286e2398a859dd37918a5",
}


class StrategicV11PowerV2Error(ValueError):
    """Raised whenever a v2 protocol, inventory, oracle, or capacity gate fails closed."""


@dataclass(frozen=True)
class ReplayIdentity:
    schema: str
    DGP_id: str
    phase: str
    replication_index: int
    perturbation_id: str
    replay_identity_sha256: str
    seed_sha256: str


@dataclass(frozen=True)
class AuthenticatedSummary:
    schema: str
    DGP_id: str
    phase: str
    replication_index: int
    perturbation_id: str
    replay_identity_sha256: str
    seed_sha256: str
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    family_scores: tuple[float | None, ...]
    outer_fold_scores: tuple[tuple[float, ...] | None, ...]
    executor_replay_sha256: str | None
    failure: str | None
    summary_sha256: str


@dataclass(frozen=True)
class OracleRow:
    configuration_id: str
    family_id: str
    valid: bool
    population_score: float | None
    weights: tuple[float, ...] | None
    failure: str | None


@dataclass(frozen=True)
class CapacityRecord:
    backend: str
    workers: int
    DGP_id: str
    replication_index: int
    replay_identity_sha256: str
    executor_replay_sha256: str | None
    failure: str | None
    wall_seconds: float
    process_CPU_user_seconds: float
    process_CPU_system_seconds: float
    worker_peak_RSS_bytes: int
    worker_exit_code: int


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11PowerV2Error(message)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _canonical_sha(value: Any) -> str:
    return _sha256_bytes(_canonical_bytes(value))


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _finite_float(token: str) -> float:
    value = float(token)
    _require(math.isfinite(value), f"nonfinite JSON number: {token}")
    return value


def strict_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(
            raw.decode("ascii"), object_pairs_hook=_strict_object,
            parse_float=_finite_float,
            parse_constant=lambda token: (_ for _ in ()).throw(StrategicV11PowerV2Error(f"nonfinite JSON number: {token}")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicV11PowerV2Error("not strict ASCII JSON") from exc
    _require(isinstance(value, dict), "JSON root must be object")
    return value


def load_and_validate_protocol(*, repo_root: Path = REPO_ROOT, verify_oracles: bool = True) -> dict[str, Any]:
    path = repo_root / PROTOCOL_PATH
    _require(path.is_file() and not path.is_symlink(), "v2 protocol missing or unsafe")
    _require(_sha256(path) == CANONICAL_PROTOCOL_SHA256, "v2 protocol full-file hash differs")
    document = strict_json_loads(path.read_bytes())
    _require(document.get("schema_version") == "2.0", "v2 schema differs")
    _require(document.get("artifact") == "stage4_strategic_v11_low_data_power_protocol_v2", "v2 artifact differs")
    _require(document.get("status") == "results_blind_successor_frozen_pending_independent_review_zero_execution_authority", "v2 status differs")
    expected_bindings = {
        "rejected_v1_independent_review": (V1_REVIEW_PATH, V1_REVIEW_SHA256),
        "v1_review_validator": (V1_REVIEW_VALIDATOR_PATH, V1_REVIEW_VALIDATOR_SHA256),
        "accepted_v11_executor": (V11_KERNEL_PATH, V11_KERNEL_SHA256),
    }
    bindings = document.get("bindings", {})
    _require(set(bindings) == set(expected_bindings), "v2 bindings differ")
    for name, (relative, digest) in expected_bindings.items():
        target = repo_root / relative
        _require(target.is_file() and not target.is_symlink() and _sha256(target) == digest, f"bound bytes differ: {name}")
        _require(bindings[name]["path"] == str(relative) and bindings[name]["sha256"] == digest, f"binding differs: {name}")
    load_and_validate_strategic_v11_low_data_power_review(repo_root=repo_root)
    inventory = document.get("inventory", {})
    _require(inventory.get("ordered_sleeves") == list(v11.ORDERED_SLEEVES), "sleeves differ")
    _require(inventory.get("families") == list(v11.FAMILY_IDS), "families differ")
    _require(inventory.get("configuration_count") == 45, "configuration count differs")
    _require(inventory.get("calibration_indices_per_DGP") == [0, 5000], "calibration range differs")
    _require(inventory.get("evaluation_indices_per_DGP") == [5000, 10000], "evaluation range differs")
    _require(inventory.get("mandatory_base_full_executor_replays") == MANDATORY_BASE_REPLAYS, "80k gate differs")
    _require(inventory.get("additional_stability_full_executor_replays") == ADDITIONAL_STABILITY_REPLAYS, "32k gate differs")
    _require(inventory.get("total_later_gate_full_executor_replays") == 112000, "112k total differs")
    _require(inventory.get("transaction_cost_rate_one_way") == 0.003 and inventory.get("surrogate_executor_permitted") is False, "executor or cost rule differs")
    identity = document.get("replay_identity", {})
    _require(identity.get("schema") == IDENTITY_SCHEMA, "identity schema differs")
    _require(identity.get("calibration_evaluation_phase_namespaces_disjoint") is True, "phase separation differs")
    _require(identity.get("replay_identity_and_executor_digest_unique_globally") is True, "digest uniqueness differs")
    dgps = document.get("DGPs", [])
    _require([item.get("id") for item in dgps] == list(ALL_DGP_IDS), "DGP registry differs")
    _require([item.get("kind") for item in dgps] == ["null"] * 4 + ["alternative"] * 4, "DGP kinds differ")
    for item in dgps[4:]:
        _require(item.get("matched_null") in NULL_DGP_IDS and item.get("target_family") in v11.FAMILY_IDS, f"alternative identity differs: {item.get('id')}")
        _require(float(item.get("oracle_minimum_margin", 0)) > 0, f"oracle margin missing: {item.get('id')}")
    inference = document.get("inference", {})
    _require(inference.get("calibration_validity") == "each_null_DGP_requires_at_least_4950_valid_of_5000_before_any_center_scale_or_critical_value", "calibration validity differs")
    _require(inference.get("evaluation_validity") == "each_of_eight_DGPs_requires_at_least_4950_valid_of_5000", "evaluation validity differs")
    _require(inference.get("alternative_success") == "global_rejection_and_frozen_family_equals_oracle_target_family", "target-specific power differs")
    stability = document.get("stability", {})
    _require(stability.get("pair_key") == ["DGP_id", "replication_index"], "stability pair key differs")
    _require(stability.get("fold_influence_threshold") == 0.34, "fold influence threshold differs")
    _require([item["id"] for item in stability.get("perturbations", [])] == list(PERTURBATION_IDS), "perturbations differ")
    capacity = document.get("capacity", {})
    _require(capacity.get("review_release_environment_pins") == [REVIEW_SHA_ENV, REVIEW_VALIDATOR_SHA_ENV], "capacity trust pins differ")
    _require(capacity.get("pilot_not_run") is True and capacity.get("capacity_or_power_conclusion") is False and capacity.get("extrapolation_authorized") is False, "capacity authority differs")
    _require(not any(document.get("gates", {}).values()), "v2 gate opened")
    _require(not any(document.get("authority", {}).values()), "v2 authority opened")
    if verify_oracles and all(value != "PENDING_GENERATION" for value in document["population_oracle"]["oracle_digest_by_alternative"].values()):
        _require(document["population_oracle"]["oracle_digest_by_alternative"] == EXPECTED_ORACLE_DIGESTS, "oracle digest registry differs")
        for dgp_id, digest in document["population_oracle"]["oracle_digest_by_alternative"].items():
            result = population_oracle(dgp_id, document=document)
            _require(result["oracle_sha256"] == digest, f"oracle digest differs: {dgp_id}")
            _require(result["identified"] is True, f"oracle target not identified: {dgp_id}")
    return document


def dgp_registry(*, document: Mapping[str, Any] | None = None) -> dict[str, Mapping[str, Any]]:
    source = document or load_and_validate_protocol()
    return {item["id"]: item for item in source["DGPs"]}


def make_replay_identity(DGP_id: str, phase: str, replication_index: int, perturbation_id: str = "none") -> ReplayIdentity:
    _require(DGP_id in ALL_DGP_IDS and phase in PHASES, "replay identity DGP or phase differs")
    _require(type(replication_index) is int and replication_index >= 0, "replication index invalid")
    if phase == "calibration":
        _require(DGP_id in NULL_DGP_IDS and replication_index in CALIBRATION_RANGE and perturbation_id == "none", "calibration identity outside frozen inventory")
    elif phase == "evaluation":
        _require(replication_index in EVALUATION_RANGE and perturbation_id == "none", "evaluation identity outside frozen inventory")
    elif phase == "stability_base":
        _require(replication_index in STABILITY_RANGE and perturbation_id == "none", "stability-base identity outside inventory")
    elif phase == "stability_perturbation":
        _require(replication_index in STABILITY_RANGE and perturbation_id in PERTURBATION_IDS, "stability perturbation identity outside inventory")
    elif phase == "capacity":
        _require(DGP_id in {NULL_DGP_IDS[0], ALTERNATIVE_DGP_IDS[-1]} and replication_index in range(2) and perturbation_id == "none", "capacity identity outside pilot")
    body = {"schema": IDENTITY_SCHEMA, "DGP_id": DGP_id, "phase": phase, "replication_index": replication_index, "perturbation_id": perturbation_id}
    identity_digest = _canonical_sha(body)
    seed_digest = _sha256_bytes(f"{ROOT_SEED_DOMAIN}|{identity_digest}".encode("utf-8"))
    return ReplayIdentity(**body, replay_identity_sha256=identity_digest, seed_sha256=seed_digest)


def _rng(identity: ReplayIdentity) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64DXSM(int.from_bytes(bytes.fromhex(identity.seed_sha256)[:16], "big")))


def _equicorrelation(rho: float) -> np.ndarray:
    return np.full((6, 6), rho, dtype=np.float64) + np.eye(6) * (1.0 - rho)


def _covariance(vol: Sequence[float], correlation: np.ndarray) -> np.ndarray:
    values = np.asarray(vol, dtype=np.float64)
    return correlation * np.outer(values, values)


def analytic_moments(DGP_id: str, *, document: Mapping[str, Any] | None = None) -> tuple[np.ndarray, np.ndarray]:
    registry = dgp_registry(document=document)
    spec = registry[DGP_id]
    if spec["kind"] == "null":
        return np.asarray(spec["base_mu"], dtype=np.float64), _covariance(spec["base_vol"], _equicorrelation(spec["base_equicorrelation"]))
    null = registry[spec["matched_null"]]
    mu = np.asarray(null["base_mu"], dtype=np.float64)
    vol = np.asarray(null["base_vol"], dtype=np.float64)
    corr = _equicorrelation(null["base_equicorrelation"])
    if DGP_id == "A1_mean_tilt_minimum":
        mu = mu + float(spec["effect"]) * np.asarray(spec["effect_loading"], dtype=np.float64)
    elif DGP_id == "A2_volatility_dispersion_minimum":
        vol = vol * np.exp(float(spec["effect"]) * np.asarray(spec["effect_loading"], dtype=np.float64))
    elif DGP_id == "A3_correlation_contrast_minimum":
        growth, defensive, effect = set(spec["growth_indices"]), set(spec["defensive_indices"]), float(spec["effect"])
        for left in range(6):
            for right in range(left + 1, 6):
                if {left, right} <= growth:
                    value = 0.2 + effect
                elif {left, right} <= defensive:
                    value = 0.2 + effect / 2.0
                else:
                    value = 0.2 - effect
                corr[left, right] = corr[right, left] = value
    elif DGP_id == "A4_crisis_mixture_minimum":
        probability = float(spec["effect"])
        normal_mu, crisis_mu = np.asarray(spec["normal_mu"]), np.asarray(spec["crisis_mu"])
        normal_cov = _covariance(spec["normal_vol"], _equicorrelation(spec["normal_equicorrelation"]))
        crisis_cov = _covariance(spec["crisis_vol"], _equicorrelation(spec["crisis_equicorrelation"]))
        mixture_mu = (1.0 - probability) * normal_mu + probability * crisis_mu
        delta = crisis_mu - normal_mu
        mixture_cov = (1.0 - probability) * normal_cov + probability * crisis_cov + probability * (1.0 - probability) * np.outer(delta, delta)
        return mixture_mu, mixture_cov
    else:
        raise StrategicV11PowerV2Error("alternative implementation missing")
    covariance = _covariance(vol, corr)
    _require(float(np.linalg.eigvalsh(covariance).min()) > 0, f"DGP covariance not positive definite: {DGP_id}")
    return mu, covariance


def generate_matrix(identity: ReplayIdentity, *, document: Mapping[str, Any] | None = None) -> np.ndarray:
    registry = dgp_registry(document=document)
    rng = _rng(identity)
    mu, covariance = analytic_moments(identity.DGP_id, document=document)
    if identity.DGP_id == "A4_crisis_mixture_minimum":
        spec = registry[identity.DGP_id]
        state = rng.random(N_MONTHS) < float(spec["effect"])
        normal = rng.multivariate_normal(spec["normal_mu"], _covariance(spec["normal_vol"], _equicorrelation(spec["normal_equicorrelation"])), size=N_MONTHS)
        crisis = rng.multivariate_normal(spec["crisis_mu"], _covariance(spec["crisis_vol"], _equicorrelation(spec["crisis_equicorrelation"])), size=N_MONTHS)
        result = np.where(state[:, None], crisis, normal)
    else:
        result = rng.multivariate_normal(mu, covariance, size=N_MONTHS)
    _require(result.shape == (148, 6) and np.isfinite(result).all(), "DGP emitted invalid matrix")
    return np.asarray(result, dtype=np.float64)


def deterministic_perturbation(base_matrix: np.ndarray, base_identity: ReplayIdentity, perturbation_id: str) -> tuple[ReplayIdentity, np.ndarray]:
    _require(base_identity.phase == "stability_base" and perturbation_id in PERTURBATION_IDS, "perturbation identity differs")
    values = np.asarray(base_matrix, dtype=np.float64)
    _require(values.shape == (148, 6) and np.isfinite(values).all(), "perturbation base matrix invalid")
    identity = make_replay_identity(base_identity.DGP_id, "stability_perturbation", base_identity.replication_index, perturbation_id)
    rng = _rng(identity)
    if perturbation_id.startswith("circular_block_"):
        length = int(perturbation_id.rsplit("_", 1)[1])
        indices: list[int] = []
        while len(indices) < 148:
            start = int(rng.integers(0, 148))
            indices.extend((start + offset) % 148 for offset in range(length))
        indices = indices[:148]
    else:
        indices = [int(rng.integers(0, 148))]
        while len(indices) < 148:
            indices.append(int(rng.integers(0, 148)) if rng.random() < 1 / 6 else (indices[-1] + 1) % 148)
    return identity, values[np.asarray(indices, dtype=np.int64)].copy()


def _risk_gate(weights: np.ndarray, covariance: np.ndarray) -> None:
    variance = float(weights @ covariance @ weights)
    _require(variance > 0 and math.isfinite(variance), "oracle variance invalid")
    shares = weights * (covariance @ weights) / variance
    _require(float(np.max(np.abs(shares))) <= 0.50 + 2e-9, "oracle risk-contribution gate failed")


def _projected_optimize(gradient: Any, start: np.ndarray, prior: np.ndarray, step: float) -> np.ndarray:
    weights = v11.project_target(start, prior)
    for iteration in range(100):
        candidate = v11.project_target(weights - step / math.sqrt(iteration + 1.0) * np.asarray(gradient(weights)), prior)
        if float(np.max(np.abs(candidate - weights))) <= 1e-4:
            return candidate
        weights = candidate
    raise StrategicV11PowerV2Error("population optimizer did not converge")


def _population_candidate(configuration: Any, mu: np.ndarray, covariance: np.ndarray) -> np.ndarray:
    parameters, family, prior = configuration.parameters, configuration.family_id, np.asarray(v11.INITIAL_HOLDINGS)
    alpha = float(parameters.get("covariance_shrinkage", 0.0))
    beta = float(parameters.get("mean_shrinkage", 0.0))
    estimated_cov = (1.0 - alpha) * covariance + alpha * np.diag(np.diag(covariance)) + np.eye(6) * 1e-10
    estimated_mu = (1.0 - beta) * mu + beta * np.full(6, float(mu.mean()))
    volatility = np.sqrt(np.diag(estimated_cov))
    if family == "fixed_policy":
        target = v7.FIXED_POLICIES[str(parameters["member_id"])]
        weights = v11.project_target(target, prior)
    elif family == "inverse_volatility":
        raw = 1.0 / volatility
        weights = v11.project_target(raw / raw.sum(), prior)
    elif family == "equal_risk_contribution":
        budget, values = np.full(6, 1 / 6), 1.0 / volatility
        values /= values.sum()
        for _ in range(200):
            old = values.copy()
            for index in range(6):
                diagonal = float(estimated_cov[index, index])
                cross = float(estimated_cov[index] @ values - diagonal * values[index])
                values[index] = (-cross + math.sqrt(cross * cross + 4 * diagonal * budget[index])) / (2 * diagonal)
            if float(np.max(np.abs(values - old))) <= 1e-8:
                break
        else:
            raise StrategicV11PowerV2Error("population ERC did not converge")
        weights = v11.project_target(values / values.sum(), prior)
    else:
        inverse_one = np.linalg.solve(estimated_cov, np.ones(6))
        minimum_start = inverse_one / inverse_one.sum()
        spectral = max(float(np.linalg.eigvalsh(estimated_cov).max()), 1e-10)
        if family == "minimum_variance":
            weights = _projected_optimize(lambda w: 2 * estimated_cov @ w, minimum_start, prior, 0.95 / (2 * spectral))
        elif family == "shrunk_mean_variance":
            risk = float(parameters["risk_aversion"])
            start = np.linalg.solve(risk * estimated_cov, estimated_mu)
            weights = _projected_optimize(lambda w: risk * estimated_cov @ w - estimated_mu, start, prior, 0.95 / (risk * spectral))
        elif family == "ellipsoidal_robust_mean_variance":
            risk, radius = float(parameters["risk_aversion"]), float(parameters["uncertainty_radius"])
            lookback = int(parameters["lookback_months"])
            uncertainty = np.diag(np.maximum(np.diag(estimated_cov) / lookback, 1e-12))
            start = np.linalg.solve(risk * estimated_cov + radius * uncertainty, estimated_mu)
            def gradient(w: np.ndarray) -> np.ndarray:
                scale = math.sqrt(max(float(w @ uncertainty @ w), 1e-18))
                return risk * estimated_cov @ w - estimated_mu + radius * (uncertainty @ w) / scale
            weights = _projected_optimize(gradient, start, prior, 0.10 / (risk * spectral))
        elif family == "maximum_diversification":
            def gradient(w: np.ndarray) -> np.ndarray:
                variance = max(float(w @ estimated_cov @ w), 1e-18)
                numerator = float(volatility @ w)
                return -(volatility / math.sqrt(variance) - numerator * (estimated_cov @ w) / variance ** 1.5)
            raw = np.maximum(np.linalg.solve(estimated_cov, volatility), 1e-12)
            weights = _projected_optimize(gradient, raw / raw.sum(), prior, 1e-5)
        else:
            raise StrategicV11PowerV2Error("unknown oracle family")
    _risk_gate(weights, estimated_cov)
    return weights


def population_oracle(DGP_id: str, *, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
    source = document or load_and_validate_protocol(verify_oracles=False)
    spec = dgp_registry(document=source)[DGP_id]
    _require(spec["kind"] == "alternative", "oracle is only defined for alternatives")
    def evaluate(candidate_DGP_id: str) -> list[OracleRow]:
        candidate_mu, candidate_covariance = analytic_moments(candidate_DGP_id, document=source)
        candidate_rows: list[OracleRow] = []
        for configuration in v11.configuration_registry():
            try:
                weights = _population_candidate(configuration, candidate_mu, candidate_covariance)
                score = float(candidate_mu @ weights - 3.0 * weights @ candidate_covariance @ weights - 0.003 * 0.5 * np.abs(weights - v11.INITIAL_HOLDINGS).sum() / 12.0)
                candidate_rows.append(OracleRow(configuration.configuration_id, configuration.family_id, True, score, tuple(float(value) for value in weights), None))
            except Exception as exc:
                candidate_rows.append(OracleRow(configuration.configuration_id, configuration.family_id, False, None, None, f"{type(exc).__name__}: {exc}"))
        return candidate_rows

    rows = evaluate(DGP_id)
    _require(len(rows) == 45 and len({row.configuration_id for row in rows}) == 45, "oracle did not evaluate all configurations")
    valid = [row for row in rows if row.valid and row.population_score is not None]
    _require(valid, "oracle has no valid candidates")
    ranks = {item.configuration_id: item.complexity_rank for item in v11.configuration_registry()}
    winner = min(valid, key=lambda row: (-float(row.population_score), ranks[row.configuration_id]))
    null_rows = evaluate(spec["matched_null"])
    null_valid = [row for row in null_rows if row.valid and row.population_score is not None]
    _require(null_valid, "matched-null oracle has no valid candidates")
    null_winner = min(null_valid, key=lambda row: (-float(row.population_score), ranks[row.configuration_id]))
    target_family = spec["target_family"]
    target_best = max((float(row.population_score) for row in valid if row.family_id == target_family), default=-math.inf)
    non_target_best = max((float(row.population_score) for row in valid if row.family_id != target_family), default=-math.inf)
    margin = target_best - non_target_best
    finite_margin = margin if math.isfinite(margin) else None
    payload = {
        "schema": "strategic-v11-power-v2-population-oracle:v1",
        "DGP_id": DGP_id,
        "target_family": target_family,
        "winner_family": winner.family_id,
        "winner_configuration_id": winner.configuration_id,
        "matched_null_DGP_id": spec["matched_null"],
        "matched_null_winner_family": null_winner.family_id,
        "matched_null_winner_configuration_id": null_winner.configuration_id,
        "target_family_margin": finite_margin,
        "rows": [asdict(row) for row in rows],
    }
    return {**payload, "identified": winner.family_id == target_family and winner.family_id != null_winner.family_id and finite_margin is not None and finite_margin >= float(spec["oracle_minimum_margin"]), "oracle_sha256": _canonical_sha(payload)}


def authenticate_summary(identity: ReplayIdentity, *, valid: bool, frozen_family_id: str | None, final_configuration_id: str | None, family_scores: Sequence[float | None], outer_fold_scores: Sequence[Sequence[float] | None], executor_replay_sha256: str | None, failure: str | None) -> AuthenticatedSummary:
    _require(len(family_scores) == 7 and len(outer_fold_scores) == 7, "summary family inventory differs")
    _require((executor_replay_sha256 is not None) == valid, "valid summary must bind one executor digest")
    if executor_replay_sha256 is not None:
        _require(len(executor_replay_sha256) == 64 and all(char in "0123456789abcdef" for char in executor_replay_sha256), "executor digest invalid")
    normalized_scores = tuple(None if item is None else float(item) for item in family_scores)
    normalized_folds = tuple(None if item is None else tuple(float(value) for value in item) for item in outer_fold_scores)
    body = {
        "schema": SUMMARY_SCHEMA, "DGP_id": identity.DGP_id, "phase": identity.phase,
        "replication_index": identity.replication_index, "perturbation_id": identity.perturbation_id,
        "replay_identity_sha256": identity.replay_identity_sha256, "seed_sha256": identity.seed_sha256,
        "valid": bool(valid), "frozen_family_id": frozen_family_id,
        "final_configuration_id": final_configuration_id, "family_scores": normalized_scores,
        "outer_fold_scores": normalized_folds, "executor_replay_sha256": executor_replay_sha256,
        "failure": failure,
    }
    return AuthenticatedSummary(**body, summary_sha256=_canonical_sha(body))


def validate_summary(row: AuthenticatedSummary) -> AuthenticatedSummary:
    _require(type(row) is AuthenticatedSummary, "summary type differs")
    identity = make_replay_identity(row.DGP_id, row.phase, row.replication_index, row.perturbation_id)
    rebuilt = authenticate_summary(identity, valid=row.valid, frozen_family_id=row.frozen_family_id, final_configuration_id=row.final_configuration_id, family_scores=row.family_scores, outer_fold_scores=row.outer_fold_scores, executor_replay_sha256=row.executor_replay_sha256, failure=row.failure)
    _require(rebuilt == row, "summary authentication failed")
    return row


def validate_inventory(rows: Sequence[AuthenticatedSummary], *, phase: str, DGP_ids: Sequence[str], indices: range, perturbation_id: str = "none", require_valid_fraction: bool = True) -> dict[str, float]:
    expected = {(dgp_id, index) for dgp_id in DGP_ids for index in indices}
    _require(len(rows) == len(expected), "summary inventory size differs")
    seen: set[tuple[str, int]] = set()
    identities: set[str] = set()
    executor_digests: set[str] = set()
    valid_counts = {dgp_id: 0 for dgp_id in DGP_ids}
    for row in rows:
        validate_summary(row)
        _require(row.phase == phase and row.perturbation_id == perturbation_id and row.DGP_id in DGP_ids, "summary inventory label differs")
        key = (row.DGP_id, row.replication_index)
        _require(key in expected and key not in seen, "summary inventory duplicate or out of range")
        _require(row.replay_identity_sha256 not in identities, "replay identity reused")
        seen.add(key); identities.add(row.replay_identity_sha256)
        if row.executor_replay_sha256 is not None:
            _require(row.executor_replay_sha256 not in executor_digests, "executor digest reused")
            executor_digests.add(row.executor_replay_sha256)
        if row.valid:
            valid_counts[row.DGP_id] += 1
    _require(seen == expected, "summary inventory incomplete")
    fractions = {dgp_id: valid_counts[dgp_id] / len(indices) for dgp_id in DGP_ids}
    if require_valid_fraction:
        _require(all(value >= 0.99 for value in fractions.values()), "independent DGP validity floor failed")
    return fractions


def assert_disjoint_inventories(calibration: Sequence[AuthenticatedSummary], evaluation: Sequence[AuthenticatedSummary]) -> None:
    validate_inventory(calibration, phase="calibration", DGP_ids=NULL_DGP_IDS, indices=CALIBRATION_RANGE)
    validate_inventory(evaluation, phase="evaluation", DGP_ids=ALL_DGP_IDS, indices=EVALUATION_RANGE)
    calibration_ids = {row.replay_identity_sha256 for row in calibration}
    evaluation_ids = {row.replay_identity_sha256 for row in evaluation}
    calibration_digests = {row.executor_replay_sha256 for row in calibration if row.executor_replay_sha256}
    evaluation_digests = {row.executor_replay_sha256 for row in evaluation if row.executor_replay_sha256}
    _require(calibration_ids.isdisjoint(evaluation_ids), "calibration/evaluation replay identities overlap")
    _require(calibration_digests.isdisjoint(evaluation_digests), "calibration/evaluation executor digests overlap")


def calibrate_familywise(calibration: Sequence[AuthenticatedSummary]) -> dict[str, Any]:
    valid_fractions = validate_inventory(calibration, phase="calibration", DGP_ids=NULL_DGP_IDS, indices=CALIBRATION_RANGE)
    grouped = {dgp_id: [row for row in calibration if row.DGP_id == dgp_id] for dgp_id in NULL_DGP_IDS}
    centers: dict[str, list[float]] = {}
    scales: dict[str, list[float]] = {}
    critical_by_null: dict[str, float] = {}
    for dgp_id, rows in grouped.items():
        matrix = np.asarray([[np.nan if score is None else score for score in row.family_scores] for row in rows], dtype=np.float64)
        center = np.nanmedian(matrix, axis=0)
        scale = np.maximum(1.4826 * np.nanmedian(np.abs(matrix - center), axis=0), 1e-8)
        _require(np.isfinite(center).all() and np.isfinite(scale).all(), f"calibration family unestimable: {dgp_id}")
        maxima = [
            math.inf if not row.valid or np.isnan(scores).any() else float(np.max((scores - center) / scale))
            for row, scores in zip(rows, matrix, strict=True)
        ]
        ordered = sorted(maxima)
        rank = min(len(ordered), math.ceil(0.95 * (len(ordered) + 1)))
        centers[dgp_id], scales[dgp_id], critical_by_null[dgp_id] = center.tolist(), scale.tolist(), ordered[rank - 1]
    return {"schema": "strategic-v11-power-v2-calibration:v1", "valid_fraction_by_null": valid_fractions, "centers": centers, "scales": scales, "critical_by_null": critical_by_null, "critical_value": max(critical_by_null.values()), "calibration_summary_digests": [row.summary_sha256 for row in calibration]}


def _binomial_cdf(k: int, n: int, probability: float) -> float:
    if k < 0: return 0.0
    if k >= n: return 1.0
    if probability <= 0: return 1.0
    if probability >= 1: return 0.0
    logs = np.asarray([math.lgamma(n + 1) - math.lgamma(index + 1) - math.lgamma(n - index + 1) + index * math.log(probability) + (n - index) * math.log1p(-probability) for index in range(k + 1)])
    maximum = float(np.max(logs))
    return float(math.exp(maximum) * np.exp(logs - maximum).sum())


def _clopper(successes: int, trials: int, side: str) -> float:
    if side == "lower" and successes == 0: return 0.0
    if side == "upper" and successes == trials: return 1.0
    target, k = ((0.95, successes - 1) if side == "lower" else (0.05, successes))
    low, high = 0.0, 1.0
    for _ in range(64):
        midpoint = (low + high) / 2
        if _binomial_cdf(k, trials, midpoint) > target: low = midpoint
        else: high = midpoint
    return (low + high) / 2


def evaluate_power(calibration_rows: Sequence[AuthenticatedSummary], evaluation_rows: Sequence[AuthenticatedSummary], calibration: Mapping[str, Any], *, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
    assert_disjoint_inventories(calibration_rows, evaluation_rows)
    _require(calibration.get("calibration_summary_digests") == [row.summary_sha256 for row in calibration_rows], "calibration result is not bound to supplied inventory")
    valid_fractions = validate_inventory(evaluation_rows, phase="evaluation", DGP_ids=ALL_DGP_IDS, indices=EVALUATION_RANGE)
    registry = dgp_registry(document=document)
    results: dict[str, Any] = {}
    trials = len(EVALUATION_RANGE)
    for dgp_id in ALL_DGP_IDS:
        rows = [row for row in evaluation_rows if row.DGP_id == dgp_id]
        matched_null = dgp_id if dgp_id in NULL_DGP_IDS else registry[dgp_id]["matched_null"]
        center, scale = np.asarray(calibration["centers"][matched_null]), np.asarray(calibration["scales"][matched_null])
        global_rejections, target_successes = 0, 0
        for row in rows:
            if not row.valid or any(score is None for score in row.family_scores):
                global_rejection = dgp_id in NULL_DGP_IDS
            else:
                global_rejection = float(np.max((np.asarray(row.family_scores) - center) / scale)) > float(calibration["critical_value"])
            global_rejections += global_rejection
            if dgp_id in ALTERNATIVE_DGP_IDS:
                target_successes += global_rejection and row.frozen_family_id == registry[dgp_id]["target_family"]
        if dgp_id in NULL_DGP_IDS:
            fraction = global_rejections / trials
            bound = _clopper(global_rejections, trials, "upper")
            passed = valid_fractions[dgp_id] >= 0.99 and fraction <= 0.05 and bound <= 0.06
            results[dgp_id] = {"global_rejections": global_rejections, "fraction": fraction, "CP_95_upper": bound, "valid_fraction": valid_fractions[dgp_id], "passed": passed}
        else:
            fraction = target_successes / trials
            bound = _clopper(target_successes, trials, "lower")
            passed = valid_fractions[dgp_id] >= 0.99 and fraction >= 0.80 and bound >= 0.78
            results[dgp_id] = {"global_rejections": global_rejections, "oracle_target_family": registry[dgp_id]["target_family"], "target_family_successes": target_successes, "target_success_fraction": fraction, "CP_95_lower": bound, "valid_fraction": valid_fractions[dgp_id], "passed": passed}
    return {"DGP_results": results, "joint_gate_passed": all(item["passed"] for item in results.values()), "authority": False}


def _average_ranks(values: Sequence[float]) -> np.ndarray:
    values_array = np.asarray(values, dtype=np.float64)
    order = np.argsort(values_array, kind="mergesort")
    ranks = np.empty(len(values_array), dtype=np.float64)
    start = 0
    while start < len(order):
        stop = start + 1
        while stop < len(order) and values_array[order[stop]] == values_array[order[start]]:
            stop += 1
        ranks[order[start:stop]] = (start + stop - 1) / 2
        start = stop
    return ranks


def fold_influence(row: AuthenticatedSummary) -> float:
    validate_summary(row)
    _require(row.valid and all(scores is not None and len(scores) == 3 for scores in row.outer_fold_scores), "fold influence requires valid three-fold rows")
    matrix = np.asarray(row.outer_fold_scores, dtype=np.float64)
    full_scores = np.median(matrix, axis=1)
    full_scale = max(float(np.std(full_scores, ddof=1)), 1e-12)
    full_rank = _average_ranks(full_scores)
    maximum = 0.0
    for omitted in range(3):
        reduced_scores = np.median(np.delete(matrix, omitted, axis=1), axis=1)
        reduced_rank = _average_ranks(reduced_scores)
        standardized_change = np.abs(reduced_scores - full_scores) / full_scale
        rank_change = np.abs(reduced_rank - full_rank) / 6.0
        maximum = max(maximum, float(np.max(np.maximum(standardized_change, rank_change))))
    return maximum


def evaluate_paired_stability(base_rows: Sequence[AuthenticatedSummary], perturbation_rows: Mapping[str, Sequence[AuthenticatedSummary]]) -> dict[str, Any]:
    validate_inventory(base_rows, phase="stability_base", DGP_ids=ALL_DGP_IDS, indices=STABILITY_RANGE)
    _require(set(perturbation_rows) == set(PERTURBATION_IDS), "perturbation registry differs")
    base_by_key = {(row.DGP_id, row.replication_index): row for row in base_rows}
    all_identities = {row.replay_identity_sha256 for row in base_rows}
    all_executor_digests = {row.executor_replay_sha256 for row in base_rows if row.executor_replay_sha256}
    results: dict[str, Any] = {}
    for perturbation_id in PERTURBATION_IDS:
        rows = perturbation_rows[perturbation_id]
        valid_fractions = validate_inventory(rows, phase="stability_perturbation", DGP_ids=ALL_DGP_IDS, indices=STABILITY_RANGE, perturbation_id=perturbation_id)
        for row in rows:
            _require(row.replay_identity_sha256 not in all_identities, "stability replay identity reused globally")
            all_identities.add(row.replay_identity_sha256)
            if row.executor_replay_sha256:
                _require(row.executor_replay_sha256 not in all_executor_digests, "stability executor digest reused globally")
                all_executor_digests.add(row.executor_replay_sha256)
        changed_by_key = {(row.DGP_id, row.replication_index): row for row in rows}
        _require(set(changed_by_key) == set(base_by_key), "paired stability keys differ")
        for dgp_id in ALL_DGP_IDS:
            pairs = [(base_by_key[(dgp_id, index)], changed_by_key[(dgp_id, index)]) for index in STABILITY_RANGE]
            denominator = len(STABILITY_RANGE)
            family_agreement = sum(left.valid and right.valid and left.frozen_family_id is not None and left.frozen_family_id == right.frozen_family_id for left, right in pairs) / denominator
            equal_family_pairs = [(left, right) for left, right in pairs if left.valid and right.valid and left.frozen_family_id is not None and left.frozen_family_id == right.frozen_family_id]
            configuration_agreement = 0.0 if not equal_family_pairs else sum(left.final_configuration_id is not None and left.final_configuration_id == right.final_configuration_id for left, right in equal_family_pairs) / len(equal_family_pairs)
            rank_consistency = 0
            maximum_influence = 0.0
            leave_one_same = True
            all_paths = True
            for left, right in pairs:
                if left.valid and right.valid and all(score is not None for score in left.family_scores + right.family_scores):
                    left_rank, right_rank = _average_ranks(left.family_scores), _average_ranks(right.family_scores)
                    rank_consistency += float(np.corrcoef(left_rank, right_rank)[0, 1]) > 0
                try:
                    maximum_influence = max(maximum_influence, fold_influence(right))
                except StrategicV11PowerV2Error:
                    maximum_influence = math.inf
                if right.valid and all(scores is not None and len(scores) == 3 for scores in right.outer_fold_scores):
                    matrix = np.asarray(right.outer_fold_scores)
                    for omitted in range(3):
                        winner = min(range(7), key=lambda index: (-float(np.median(np.delete(matrix[index], omitted))), index))
                        leave_one_same = leave_one_same and v11.FAMILY_IDS[winner] == right.frozen_family_id
                else:
                    leave_one_same = False; all_paths = False
            rank_fraction = rank_consistency / denominator
            passed = valid_fractions[dgp_id] >= 0.99 and family_agreement >= 0.85 and configuration_agreement >= 0.80 and rank_fraction >= 0.90 and maximum_influence <= 0.34 and leave_one_same and all_paths
            results[f"{dgp_id}|{perturbation_id}"] = {"valid_fraction": valid_fractions[dgp_id], "paired_family_agreement": family_agreement, "paired_configuration_agreement": configuration_agreement, "paired_rank_direction": rank_fraction, "maximum_fold_influence": maximum_influence, "leave_one_fold_out_same_family": leave_one_same, "all_three_paths_valid": all_paths, "passed": passed}
    return {"pair_results": results, "joint_gate_passed": all(item["passed"] for item in results.values()), "authority": False}


def _read_release_pin(name: str) -> str:
    value = os.getenv(name, "")
    _require(len(value) == 64 and all(char in "0123456789abcdef" for char in value), f"trusted release pin absent: {name}")
    return value


def validate_capacity_review_gate(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    review_path, validator_path = repo_root / FUTURE_REVIEW_PATH, repo_root / FUTURE_REVIEW_VALIDATOR_PATH
    _require(review_path.is_file() and not review_path.is_symlink(), "exact v2 review missing or unsafe")
    _require(validator_path.is_file() and not validator_path.is_symlink(), "exact v2 review validator missing or unsafe")
    review_pin, validator_pin = _read_release_pin(REVIEW_SHA_ENV), _read_release_pin(REVIEW_VALIDATOR_SHA_ENV)
    review_raw, validator_raw = review_path.read_bytes(), validator_path.read_bytes()
    _require(_sha256_bytes(review_raw) == review_pin, "review release pin differs")
    _require(_sha256_bytes(validator_raw) == validator_pin, "review validator release pin differs before import")
    spec = importlib.util.spec_from_file_location("_authenticated_strategic_v11_power_v2_review", validator_path)
    _require(spec is not None and spec.loader is not None, "authenticated review validator cannot load")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    validator = getattr(module, "validate_strategic_v11_low_data_power_v2_review", None)
    _require(callable(validator), "strict v2 review semantic validator missing")
    payload = strict_json_loads(review_raw)
    validated = validator(payload, repo_root=repo_root, require_canonical=True, verify_bound_files=True)
    _require(isinstance(validated, Mapping), "strict review validator returned invalid result")
    verdict = payload.get("verdict", {})
    _require(payload.get("severity_counts", {}).get("P0") == 0 and payload.get("severity_counts", {}).get("P1") == 0, "blocking v2 review findings remain")
    _require(verdict.get("exact_package_accepted") is True and verdict.get("capacity_pilot_execution_authorized") is True, "capacity pilot not authorized")
    _require(verdict.get("synthetic_power_execution_authorized") is False and verdict.get("full_112000_replay_execution_authorized") is False, "review opened full execution")
    return dict(validated)


def _month_labels() -> tuple[str, ...]:
    labels, year, month = [], 2000, 1
    for _ in range(148):
        labels.append(date(year, month, calendar.monthrange(year, month)[1]).isoformat())
        month += 1
        if month == 13: year, month = year + 1, 1
    return tuple(labels)


def _execute_capacity_record(payload: tuple[str, int, str, int]) -> CapacityRecord:
    DGP_id, index, backend, workers = payload
    identity = make_replay_identity(DGP_id, "capacity", index)
    started, before = time.perf_counter(), resource.getrusage(resource.RUSAGE_SELF)
    try:
        matrix = generate_matrix(identity)
        calendar_contract = v11.authenticate_eligible_calendar(_month_labels(), source_kind="synthetic_test_fixture", source_artifact_sha256=identity.replay_identity_sha256)
        result = v11.execute_tournament_synthetic_v11_low_data(matrix, calendar_contract)
        digest, failure, exit_code = v11.complete_replay_digest_v11_low_data(result), result.failure_reason, 0
    except Exception as exc:
        digest, failure, exit_code = None, f"{type(exc).__name__}: {exc}", 1
    after = resource.getrusage(resource.RUSAGE_SELF)
    rss = int(after.ru_maxrss if os.uname().sysname == "Darwin" else after.ru_maxrss * 1024)
    return CapacityRecord(backend, workers, DGP_id, index, identity.replay_identity_sha256, digest, failure, time.perf_counter() - started, after.ru_utime - before.ru_utime, after.ru_stime - before.ru_stime, rss, exit_code)


def _checkpoint(records: Sequence[CapacityRecord]) -> dict[str, Any]:
    rows = sorted((asdict(row) for row in records), key=lambda row: (row["backend"], row["DGP_id"], row["replication_index"]))
    body = {"schema": "strategic-v11-power-v2-capacity-checkpoint:v1", "records": rows}
    return {**body, "checkpoint_SHA256": _canonical_sha(body)}


def run_capacity_pilot(checkpoint_path: Path, *, repo_root: Path = REPO_ROOT, resume: bool = False) -> dict[str, Any]:
    """Execute only the four-replay-per-backend capacity pilot after authenticated review."""
    load_and_validate_protocol(repo_root=repo_root)
    validate_capacity_review_gate(repo_root=repo_root)
    _require(not checkpoint_path.is_symlink(), "checkpoint symlink rejected")
    records: list[CapacityRecord] = []
    if checkpoint_path.exists():
        _require(resume, "existing checkpoint requires explicit resume")
        payload = strict_json_loads(checkpoint_path.read_bytes())
        claimed = payload.pop("checkpoint_SHA256", None)
        _require(_canonical_sha(payload) == claimed, "checkpoint authentication failed")
        records = [CapacityRecord(**row) for row in payload["records"]]
    completed = {(row.backend, row.DGP_id, row.replication_index) for row in records}
    tasks = [(DGP_id, index) for DGP_id in (NULL_DGP_IDS[0], ALTERNATIVE_DGP_IDS[-1]) for index in range(2)]
    skipped = sorted(row.replay_identity_sha256 for row in records)
    def persist() -> None:
        payload = _checkpoint(records)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = checkpoint_path.with_name(f".{checkpoint_path.name}.{os.getpid()}.tmp")
        with temporary.open("x", encoding="ascii") as handle:
            json.dump(payload, handle, sort_keys=True, separators=(",", ":"), allow_nan=False)
            handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, checkpoint_path)
    new_count = 0
    serial_started, serial_usage = time.perf_counter(), resource.getrusage(resource.RUSAGE_SELF)
    for DGP_id, index in tasks:
        if ("serial", DGP_id, index) not in completed:
            records.append(_execute_capacity_record((DGP_id, index, "serial", 1))); persist(); new_count += 1
            if not resume and new_count == 2:
                return {"schema": "strategic-v11-power-v2-capacity-forced-restart:v1", "checkpoint_SHA256": _checkpoint(records)["checkpoint_SHA256"], "completed": 2, "restart_required": True, "power_conclusion": None, "capacity_conclusion": None}
    _require(resume and len(skipped) == 2, "frozen checkpoint/restart evidence missing")
    serial_after = resource.getrusage(resource.RUSAGE_SELF)
    serial_metrics = {"backend_end_to_end_wall_seconds": time.perf_counter() - serial_started, "process_CPU_user_seconds": serial_after.ru_utime - serial_usage.ru_utime, "process_CPU_system_seconds": serial_after.ru_stime - serial_usage.ru_stime}
    process_payloads = [(DGP_id, index, "process", 2) for DGP_id, index in tasks if ("process", DGP_id, index) not in completed]
    process_started, child_before = time.perf_counter(), resource.getrusage(resource.RUSAGE_CHILDREN)
    if process_payloads:
        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as pool:
            for row in pool.map(_execute_capacity_record, process_payloads, chunksize=1): records.append(row); persist()
    child_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    process_metrics = {"backend_end_to_end_wall_seconds": time.perf_counter() - process_started, "process_CPU_user_seconds": child_after.ru_utime - child_before.ru_utime, "process_CPU_system_seconds": child_after.ru_stime - child_before.ru_stime}
    paired: dict[tuple[str, int], dict[str, CapacityRecord]] = {}
    for row in records: paired.setdefault((row.DGP_id, row.replication_index), {})[row.backend] = row
    equivalent = len(paired) == 4 and all(set(pair) == {"serial", "process"} and pair["serial"].executor_replay_sha256 == pair["process"].executor_replay_sha256 and pair["serial"].failure == pair["process"].failure for pair in paired.values())
    parent = resource.getrusage(resource.RUSAGE_SELF)
    worker_rss = [row.worker_peak_RSS_bytes for row in records if row.backend == "process"]
    return {"schema": "strategic-v11-power-v2-capacity-result:v1", "records": [asdict(row) for row in records], "serial_metrics": serial_metrics, "process_metrics": process_metrics, "parent_peak_RSS_bytes": int(parent.ru_maxrss if os.uname().sysname == "Darwin" else parent.ru_maxrss * 1024), "aggregate_worker_reported_peak_RSS_bytes": sum(worker_rss), "maximum_worker_peak_RSS_bytes": max(worker_rss, default=0), "worker_exit_codes": [row.worker_exit_code for row in records if row.backend == "process"], "checkpoint_SHA256": _checkpoint(records)["checkpoint_SHA256"], "restart_skipped_exact_replay_identities": skipped, "serial_parallel_digest_equivalence": equivalent, "power_conclusion": None, "capacity_conclusion": None, "extrapolation_authorized": False, "full_execution_authorized": False}


__all__ = [
    "ADDITIONAL_STABILITY_REPLAYS", "ALL_DGP_IDS", "ALTERNATIVE_DGP_IDS",
    "AuthenticatedSummary", "CALIBRATION_RANGE", "CANONICAL_PROTOCOL_SHA256",
    "CapacityRecord", "EVALUATION_RANGE",
    "EXPECTED_ORACLE_DIGESTS", "FUTURE_REVIEW_PATH", "FUTURE_REVIEW_VALIDATOR_PATH",
    "IDENTITY_SCHEMA", "MANDATORY_BASE_REPLAYS", "NULL_DGP_IDS", "OracleRow",
    "PERTURBATION_IDS", "PROTOCOL_PATH", "REVIEW_SHA_ENV", "REVIEW_VALIDATOR_SHA_ENV",
    "ReplayIdentity", "STABILITY_RANGE", "StrategicV11PowerV2Error",
    "analytic_moments", "assert_disjoint_inventories", "authenticate_summary",
    "calibrate_familywise", "deterministic_perturbation", "dgp_registry",
    "evaluate_paired_stability", "evaluate_power", "fold_influence", "generate_matrix",
    "load_and_validate_protocol", "make_replay_identity", "population_oracle",
    "run_capacity_pilot", "strict_json_loads", "validate_capacity_review_gate",
    "validate_inventory", "validate_summary",
]
