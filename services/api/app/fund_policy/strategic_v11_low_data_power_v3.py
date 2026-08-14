"""Results-blind v3 power protocol for the accepted N=148 strategic executor.

This module defines protocol validation and synthetic-only evidence machinery.  It
does not authorize the capacity pilot, the 112k study, empirical inference, or
capital deployment.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import resource
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

import numpy as np

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_tournament_kernel_v7 as v7


REPO_ROOT = Path(__file__).resolve().parents[4]
PROTOCOL_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-2026-08-08.json")
CANONICAL_PROTOCOL_SHA256 = "ef6a05cd9fe999b0085e3de110aa8415ead7dd932255a0df8e7dc74132c7050b"
V2_REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json")
V2_REVIEW_SHA256 = "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655"
FUTURE_REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json")
REVIEW_SHA_ENV = "FUND_STRATEGIC_V11_POWER_V3_REVIEW_SHA256"
ROOT_SEED_DOMAIN = "strategic-v11-power-v3-seed"
N_MONTHS = 148
CALIBRATION_RANGE = range(0, 5_000)
EVALUATION_RANGE = range(5_000, 10_000)
STABILITY_RANGE = range(0, 1_000)
MANDATORY_BASE_REPLAYS = 80_000
ADDITIONAL_STABILITY_REPLAYS = 32_000
TOTAL_REPLAYS = 112_000
NULL_DGP_IDS = ("N1_mean_tilt_zero", "N2_volatility_dispersion_zero", "N3_correlation_contrast_zero", "N4_crisis_mixture_zero")
ALTERNATIVE_DGP_IDS = ("A1_mean_tilt_minimum", "A2_volatility_dispersion_minimum", "A3_correlation_contrast_minimum", "A4_crisis_mixture_minimum")
ALL_DGP_IDS = NULL_DGP_IDS + ALTERNATIVE_DGP_IDS
PERTURBATION_IDS = ("circular_block_3", "circular_block_6", "circular_block_12", "stationary_block_mean_6")
PHASES = {"calibration", "evaluation", "stability_base", "stability_perturbation", "capacity"}
IDENTITY_SCHEMA = "strategic-v11-power-v3-replay-identity:v1"
SUMMARY_SCHEMA = "strategic-v11-power-v3-trusted-summary:v1"
CALIBRATION_SCHEMA = "strategic-v11-power-v3-calibration:v1"

TRUSTED_V11_FILES = {
    "preregistration": (Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-2026-08-08.json"), "007d080b662b3e29edad05b39bd3ea82ec111f5cb18aa8f36b520bea6f8ef2dc"),
    "validator": (Path("services/api/app/fund_policy/strategic_tournament_v11_low_data.py"), "0278d7f51a11c612077d90259a274ee6bbd7c44ee89c8c8e6bd908e0e375b146"),
    "kernel": (Path("services/api/app/fund_policy/strategic_tournament_kernel_v11_low_data.py"), "55e1b653aef5623f095e078f8298f7a788682013b2636520bb854afb0df0791b"),
    "validator_tests": (Path("services/api/tests/test_strategic_tournament_v11_low_data.py"), "c2627b6d09067cd57edc3a3d6ca7e3022e319c2fc4d628e47e9ed3413cc60a4a"),
    "kernel_tests": (Path("services/api/tests/test_strategic_tournament_kernel_v11_low_data.py"), "262ce9e47444d23ff7ed596681702d96265df2cb6cc03b35fe3ea210a951766f"),
    "accepted_review": (Path("docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json"), "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694"),
    "review_validator": (Path("services/api/app/fund_policy/strategic_tournament_v11_low_data_review.py"), "d5365e3b2350df934d0d6fdbd97243c0fa633c44c042603cd07bc2a46d0ffd80"),
    "review_tests": (Path("services/api/tests/test_strategic_tournament_v11_low_data_review.py"), "5dc6d436f15103c5522570f7fe74b905c428311227e564b1b3db35afee81c9f7"),
}
EXPECTED_CONFIG_REGISTRY_SHA256 = "c80b154199b5c5f796013eb4431a9ed2419f08ac7ff38f3ddc826d7931c1f01d"
EXPECTED_RUNTIME_SEMANTICS_SHA256 = "4c448b3fa5aad8af2a954afccf7cdaad74366426f195aec4b63ef561d7c4d2c5"


class StrategicV11PowerV3Error(ValueError):
    """Fail-closed v3 protocol error."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11PowerV3Error(message)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _canonical_sha(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def strict_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        result = json.loads(
            raw.decode("ascii"), object_pairs_hook=_strict_object,
            parse_float=lambda token: _finite_number(token),
            parse_constant=lambda token: (_ for _ in ()).throw(StrategicV11PowerV3Error(f"nonfinite JSON number: {token}")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicV11PowerV3Error("not strict ASCII JSON") from exc
    _require(isinstance(result, dict), "JSON root must be object")
    return result


def _finite_number(token: str) -> float:
    value = float(token)
    _require(math.isfinite(value), f"nonfinite JSON number: {token}")
    return value


def trusted_executor_manifest(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    files: dict[str, dict[str, str]] = {}
    for name, (relative, expected) in TRUSTED_V11_FILES.items():
        path = repo_root / relative
        _require(path.is_file() and not path.is_symlink() and _sha(path) == expected, f"trusted v11 bytes differ: {name}")
        files[name] = {"path": str(relative), "sha256": expected}
    configurations = [
        {"configuration_id": item.configuration_id, "family_id": item.family_id, "parameters": dict(item.parameters), "complexity_rank": item.complexity_rank}
        for item in v11.configuration_registry()
    ]
    config_sha = _canonical_sha(configurations)
    runtime_sha = v11.runtime_semantics_sha256()
    _require(len(configurations) == 45 and len({item["configuration_id"] for item in configurations}) == 45, "trusted configuration inventory differs")
    _require(config_sha == EXPECTED_CONFIG_REGISTRY_SHA256, "trusted configuration registry differs")
    _require(runtime_sha == EXPECTED_RUNTIME_SEMANTICS_SHA256, "trusted runtime semantics differ")
    body = {"schema": "strategic-v11-power-v3-trusted-executor:v1", "files": files, "configuration_registry": configurations, "configuration_registry_sha256": config_sha, "runtime_semantics_sha256": runtime_sha}
    return {**body, "trusted_executor_manifest_sha256": _canonical_sha(body)}


def load_and_validate_protocol(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    path = repo_root / PROTOCOL_PATH
    _require(path.is_file() and not path.is_symlink(), "v3 protocol missing or unsafe")
    _require(_sha(path) == CANONICAL_PROTOCOL_SHA256, "v3 protocol full-file hash differs")
    document = strict_json_loads(path.read_bytes())
    _require(document.get("schema_version") == "3.0" and document.get("artifact") == "stage4_strategic_v11_low_data_power_protocol_v3", "v3 identity differs")
    binding = document.get("bindings", {}).get("rejected_v2_independent_review", {})
    _require(binding.get("path") == str(V2_REVIEW_PATH) and binding.get("sha256") == V2_REVIEW_SHA256, "v2 review binding differs")
    _require(_sha(repo_root / V2_REVIEW_PATH) == V2_REVIEW_SHA256, "bound v2 review bytes differ")
    manifest = trusted_executor_manifest(repo_root=repo_root)
    _require(document.get("trusted_executor", {}).get("manifest_sha256") == manifest["trusted_executor_manifest_sha256"], "trusted executor manifest binding differs")
    inventory = document.get("inventory", {})
    _require(inventory.get("configuration_count") == 45 and inventory.get("mandatory_base_full_executor_replays") == 80_000, "base inventory differs")
    _require(inventory.get("additional_stability_full_executor_replays") == 32_000 and inventory.get("total_full_executor_replays") == 112_000, "112k inventory differs")
    _require(document.get("population_oracle", {}).get("all_45_configurations_must_be_valid") is True, "45-valid oracle rule differs")
    _require(document.get("population_oracle", {}).get("below_boundary_counterexample_required") is True, "boundary counterexample rule differs")
    _require(document.get("inference", {}).get("calibration_object_content_addressed") is True, "calibration binding differs")
    _require(document.get("study_manifest", {}).get("global_row_count") == TOTAL_REPLAYS, "global study manifest differs")
    _require(document.get("capacity", {}).get("pilot_not_run") is True, "pilot status differs")
    _require(not any(document.get("gates", {}).values()) and not any(document.get("authority", {}).values()), "v3 authority opened")
    return document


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
class TrustedSummary:
    schema: str
    DGP_id: str
    phase: str
    replication_index: int
    perturbation_id: str
    replay_identity_sha256: str
    seed_sha256: str
    trusted_executor_manifest_sha256: str
    valid: bool
    frozen_family_id: str | None
    final_configuration_id: str | None
    family_scores: tuple[float | None, ...]
    outer_fold_scores: tuple[tuple[float, ...] | None, ...]
    complete_executor_replay_sha256: str
    failure: str | None
    summary_sha256: str


@dataclass(frozen=True)
class OracleRow:
    configuration_id: str
    family_id: str
    valid: bool
    population_score: float
    weights: tuple[float, ...]
    maximum_absolute_risk_contribution: float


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
    worker_pid: int
    worker_peak_RSS_bytes: int
    worker_process_exit_status: int


def make_replay_identity(DGP_id: str, phase: str, replication_index: int, perturbation_id: str = "none") -> ReplayIdentity:
    _require(DGP_id in ALL_DGP_IDS and phase in PHASES and type(replication_index) is int, "replay identity differs")
    if phase == "calibration":
        _require(replication_index in CALIBRATION_RANGE and perturbation_id == "none", "calibration identity outside inventory")
    elif phase == "evaluation":
        _require(replication_index in EVALUATION_RANGE and perturbation_id == "none", "evaluation identity outside inventory")
    elif phase == "stability_base":
        _require(replication_index in STABILITY_RANGE and perturbation_id == "none", "stability base identity outside inventory")
    elif phase == "stability_perturbation":
        _require(replication_index in STABILITY_RANGE and perturbation_id in PERTURBATION_IDS, "stability perturbation identity outside inventory")
    else:
        _require(DGP_id in {NULL_DGP_IDS[0], ALTERNATIVE_DGP_IDS[-1]} and replication_index in range(2) and perturbation_id == "none", "capacity identity outside pilot")
    body = {"schema": IDENTITY_SCHEMA, "DGP_id": DGP_id, "phase": phase, "replication_index": replication_index, "perturbation_id": perturbation_id}
    digest = _canonical_sha(body)
    return ReplayIdentity(**body, replay_identity_sha256=digest, seed_sha256=hashlib.sha256(f"{ROOT_SEED_DOMAIN}|{digest}".encode()).hexdigest())


def _result_outer_fold_scores(result: Any, family: str) -> tuple[float, ...] | None:
    item = result.family_results[family]
    if not item.valid or len(item.outer_path_ids) != 3:
        return None
    scores: list[float] = []
    for path_id in item.outer_path_ids:
        path = result.paths[path_id]
        if not path.valid:
            return None
        scores.append(float(v7.certainty_equivalent(path.net_returns)))
    return tuple(scores)


def trusted_summary_from_result(identity: ReplayIdentity, result: Any, *, repo_root: Path = REPO_ROOT) -> TrustedSummary:
    """Construct evidence only from a complete result produced by the pinned v11 package."""
    manifest = trusted_executor_manifest(repo_root=repo_root)
    _require(type(result) is v11.TournamentResult and result.n_returns == N_MONTHS, "complete v11 TournamentResult required")
    digest = v11.complete_replay_digest_v11_low_data(result)
    family_scores = tuple(result.family_results[family].score for family in v11.FAMILY_IDS)
    folds = tuple(_result_outer_fold_scores(result, family) for family in v11.FAMILY_IDS)
    body = {
        "schema": SUMMARY_SCHEMA, "DGP_id": identity.DGP_id, "phase": identity.phase,
        "replication_index": identity.replication_index, "perturbation_id": identity.perturbation_id,
        "replay_identity_sha256": identity.replay_identity_sha256, "seed_sha256": identity.seed_sha256,
        "trusted_executor_manifest_sha256": manifest["trusted_executor_manifest_sha256"],
        "valid": result.valid, "frozen_family_id": result.frozen_family_id,
        "final_configuration_id": result.final_configuration_id, "family_scores": family_scores,
        "outer_fold_scores": folds, "complete_executor_replay_sha256": digest,
        "failure": result.failure_reason,
    }
    return TrustedSummary(**body, summary_sha256=_canonical_sha(body))


def validate_trusted_summary(row: TrustedSummary, *, repo_root: Path = REPO_ROOT) -> TrustedSummary:
    _require(type(row) is TrustedSummary, "trusted summary type differs")
    identity = make_replay_identity(row.DGP_id, row.phase, row.replication_index, row.perturbation_id)
    manifest = trusted_executor_manifest(repo_root=repo_root)
    _require(row.replay_identity_sha256 == identity.replay_identity_sha256 and row.seed_sha256 == identity.seed_sha256, "summary identity differs")
    _require(row.trusted_executor_manifest_sha256 == manifest["trusted_executor_manifest_sha256"], "summary executor provenance differs")
    _require(len(row.family_scores) == 7 and len(row.outer_fold_scores) == 7, "summary family inventory differs")
    _require(row.frozen_family_id in v11.FAMILY_IDS or row.frozen_family_id is None, "summary family differs")
    config_ids = {item.configuration_id for item in v11.configuration_registry()}
    _require(row.final_configuration_id in config_ids or row.final_configuration_id is None, "summary configuration differs")
    body = asdict(row); claimed = body.pop("summary_sha256")
    _require(_canonical_sha(body) == claimed, "summary digest differs")
    return row


def _equicorrelation(rho: float) -> np.ndarray:
    return np.full((6, 6), rho) + np.eye(6) * (1.0 - rho)


def _covariance(vol: Sequence[float], corr: np.ndarray) -> np.ndarray:
    values = np.asarray(vol, dtype=np.float64)
    return corr * np.outer(values, values)


EFFECT_SPECS: dict[str, dict[str, Any]] = {
    "A1_mean_tilt_minimum": {"matched_null": NULL_DGP_IDS[0], "target_family": "shrunk_mean_variance", "upper": 0.01, "ticks": 128, "loading": [1, -1 / 3, 1, 1, 2 / 3, 2 / 3]},
    "A2_volatility_dispersion_minimum": {"matched_null": NULL_DGP_IDS[1], "target_family": "fixed_policy", "upper": 0.02, "ticks": 128, "loading": [0.5, -0.5, 0.5, 0, -0.25, -0.25]},
    "A3_correlation_contrast_minimum": {"matched_null": NULL_DGP_IDS[2], "target_family": "fixed_policy", "upper": 0.05, "ticks": 128, "growth": [0, 2], "defensive": [1, 3, 4, 5]},
    "A4_crisis_mixture_minimum": {"matched_null": NULL_DGP_IDS[3], "target_family": "fixed_policy", "upper": 0.01, "ticks": 128},
}
ORACLE_MARGIN = 1e-6


def analytic_moments(DGP_id: str, effect: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    _require(DGP_id in ALL_DGP_IDS and effect >= 0 and math.isfinite(effect), "DGP or effect invalid")
    mu = np.full(6, 0.002); vol = np.full(6, 0.04); corr = _equicorrelation(0.5)
    if DGP_id in NULL_DGP_IDS:
        effect = 0.0
    elif DGP_id == ALTERNATIVE_DGP_IDS[0]:
        mu += effect * np.asarray(EFFECT_SPECS[DGP_id]["loading"])
    elif DGP_id == ALTERNATIVE_DGP_IDS[1]:
        vol *= np.exp(effect * np.asarray(EFFECT_SPECS[DGP_id]["loading"]))
    elif DGP_id == ALTERNATIVE_DGP_IDS[2]:
        growth, defensive = set(EFFECT_SPECS[DGP_id]["growth"]), set(EFFECT_SPECS[DGP_id]["defensive"])
        for left in range(6):
            for right in range(left + 1, 6):
                delta = effect if {left, right} <= growth else effect / 2 if {left, right} <= defensive else -effect
                corr[left, right] = corr[right, left] = 0.5 + delta
    elif DGP_id == ALTERNATIVE_DGP_IDS[3]:
        normal_mu = mu
        crisis_mu = np.asarray([-0.02, 0.002, -0.04, 0.012, 0.006, 0.008])
        normal_cov = _covariance(vol, corr)
        crisis_cov = _covariance([0.05, 0.02, 0.06, 0.045, 0.035, 0.04], corr)
        mixture_mu = (1 - effect) * normal_mu + effect * crisis_mu
        delta = crisis_mu - normal_mu
        return mixture_mu, (1 - effect) * normal_cov + effect * crisis_cov + effect * (1 - effect) * np.outer(delta, delta)
    covariance = _covariance(vol, corr)
    _require(float(np.linalg.eigvalsh(covariance).min()) > 0, "population covariance not positive definite")
    return mu, covariance


def _population_candidate(configuration: Any, mu: np.ndarray, covariance: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    parameters, family, prior = configuration.parameters, configuration.family_id, np.asarray(v11.INITIAL_HOLDINGS)
    alpha, beta = float(parameters.get("covariance_shrinkage", 0)), float(parameters.get("mean_shrinkage", 0))
    estimated_cov = (1 - alpha) * covariance + alpha * np.diag(np.diag(covariance)) + np.eye(6) * 1e-10
    estimated_mu = (1 - beta) * mu + beta * np.full(6, float(mu.mean()))
    volatility = np.sqrt(np.diag(estimated_cov))
    if family == "fixed_policy":
        raw = v7.FIXED_POLICIES[str(parameters["member_id"])]
    elif family == "inverse_volatility":
        raw = 1 / volatility
    elif family == "equal_risk_contribution":
        raw = 1 / volatility
    elif family == "minimum_variance":
        raw = np.linalg.solve(estimated_cov, np.ones(6))
    elif family == "maximum_diversification":
        raw = np.linalg.solve(estimated_cov, volatility)
    elif family == "shrunk_mean_variance":
        raw = np.linalg.solve(float(parameters["risk_aversion"]) * estimated_cov, estimated_mu)
    elif family == "ellipsoidal_robust_mean_variance":
        radius, risk, lookback = float(parameters["uncertainty_radius"]), float(parameters["risk_aversion"]), int(parameters["lookback_months"])
        uncertainty = np.diag(np.maximum(np.diag(estimated_cov) / lookback, 1e-12))
        raw = np.linalg.solve(risk * estimated_cov + radius * uncertainty, estimated_mu)
    else:
        raise StrategicV11PowerV3Error("unknown family")
    raw_array = np.asarray(raw, dtype=np.float64)
    weights = v11.project_target(raw_array / float(raw_array.sum()), prior)
    variance = float(weights @ estimated_cov @ weights)
    shares = weights * (estimated_cov @ weights) / variance
    maximum = float(np.max(np.abs(shares)))
    _require(maximum <= 0.5 + 2e-9, "population risk-contribution gate failed")
    return weights, estimated_cov


def population_oracle(DGP_id: str, effect: float) -> dict[str, Any]:
    _require(DGP_id in ALTERNATIVE_DGP_IDS, "population oracle requires alternative")
    mu, covariance = analytic_moments(DGP_id, effect)
    rows: list[OracleRow] = []
    for configuration in v11.configuration_registry():
        weights, risk_cov = _population_candidate(configuration, mu, covariance)
        score = float(mu @ weights - 3 * weights @ covariance @ weights - 0.003 * 0.5 * np.abs(weights - v11.INITIAL_HOLDINGS).sum() / 12)
        shares = weights * (risk_cov @ weights) / float(weights @ risk_cov @ weights)
        rows.append(OracleRow(configuration.configuration_id, configuration.family_id, True, score, tuple(map(float, weights)), float(np.max(np.abs(shares)))))
    _require(len(rows) == 45 and len({row.configuration_id for row in rows}) == 45 and all(row.valid for row in rows), "all 45 population configurations must be valid")
    ranks = {item.configuration_id: item.complexity_rank for item in v11.configuration_registry()}
    winner = min(rows, key=lambda row: (-row.population_score, ranks[row.configuration_id]))
    target = EFFECT_SPECS[DGP_id]["target_family"]
    target_best = max(row.population_score for row in rows if row.family_id == target)
    competitor = max(row.population_score for row in rows if row.family_id != target)
    body = {"schema": "strategic-v11-power-v3-population-oracle:v1", "DGP_id": DGP_id, "effect_hex": float(effect).hex(), "target_family": target, "winner_family": winner.family_id, "winner_configuration_id": winner.configuration_id, "target_family_margin_hex": float(target_best - competitor).hex(), "rows": [asdict(row) for row in rows]}
    return {**body, "identified": winner.family_id == target and target_best - competitor >= ORACLE_MARGIN, "oracle_sha256": _canonical_sha(body)}


def solve_effect_boundary(DGP_id: str) -> dict[str, Any]:
    """Find the first passing point on the frozen integer grid by exact bisection."""
    spec = EFFECT_SPECS[DGP_id]; ticks = int(spec["ticks"]); quantum = float(spec["upper"]) / ticks
    cache: dict[int, dict[str, Any]] = {}
    def evaluate(index: int) -> dict[str, Any]:
        if index not in cache:
            cache[index] = population_oracle(DGP_id, index * quantum)
        return cache[index]
    _require(not evaluate(0)["identified"] and evaluate(ticks)["identified"], "effect grid endpoints do not bracket boundary")
    low, high = 0, ticks
    while high - low > 1:
        middle = (low + high) // 2
        if evaluate(middle)["identified"]: high = middle
        else: low = middle
    # Exact monotonicity is checked at every frozen grid point, not inferred from bisection.
    states = [bool(evaluate(index)["identified"]) for index in range(ticks + 1)]
    _require(states == [False] * high + [True] * (ticks + 1 - high), "effect identification is not monotone on frozen grid")
    boundary, below = evaluate(high), evaluate(high - 1)
    payload = {"schema": "strategic-v11-power-v3-effect-boundary:v1", "DGP_id": DGP_id, "grid_ticks": ticks, "quantum_hex": quantum.hex(), "boundary_tick": high, "boundary_effect_hex": (high * quantum).hex(), "below_boundary_tick": high - 1, "below_boundary_effect_hex": ((high - 1) * quantum).hex(), "boundary_oracle_sha256": boundary["oracle_sha256"], "below_boundary_oracle_sha256": below["oracle_sha256"], "boundary_identified": boundary["identified"], "below_boundary_identified": below["identified"], "all_45_valid_at_boundary": len(boundary["rows"]) == 45 and all(row["valid"] for row in boundary["rows"]), "all_45_valid_below_boundary": len(below["rows"]) == 45 and all(row["valid"] for row in below["rows"])}
    return {**payload, "boundary_certificate_sha256": _canonical_sha(payload)}


def calibration_result(rows: Sequence[TrustedSummary]) -> dict[str, Any]:
    """Produce a content-addressed calibration object bound to exact records."""
    ordered = sorted((validate_trusted_summary(row) for row in rows), key=lambda row: (row.DGP_id, row.replication_index))
    _require(len(ordered) == len(NULL_DGP_IDS) * len(CALIBRATION_RANGE), "calibration inventory cardinality differs")
    record_sha = _canonical_sha([asdict(row) for row in ordered])
    centers: dict[str, list[float]] = {}; scales: dict[str, list[float]] = {}; critical: dict[str, float] = {}
    for DGP_id in NULL_DGP_IDS:
        subset = [row for row in ordered if row.DGP_id == DGP_id]
        minimum_valid = math.ceil(0.99 * len(CALIBRATION_RANGE))
        _require(len(subset) == len(CALIBRATION_RANGE) and sum(row.valid for row in subset) >= minimum_valid, f"calibration validity failed: {DGP_id}")
        matrix = np.asarray([[float(score) for score in row.family_scores] for row in subset if row.valid and all(score is not None for score in row.family_scores)])
        center = np.median(matrix, axis=0); scale = np.maximum(np.std(matrix, axis=0, ddof=1), 1e-12)
        maxima = sorted(float(np.max((values - center) / scale)) for values in matrix)
        rank = min(len(maxima), math.ceil(0.95 * (len(maxima) + 1)))
        centers[DGP_id], scales[DGP_id], critical[DGP_id] = center.tolist(), scale.tolist(), maxima[rank - 1]
    body = {"schema": CALIBRATION_SCHEMA, "inventory_records_sha256": record_sha, "ordered_summary_sha256": [row.summary_sha256 for row in ordered], "centers": centers, "scales": scales, "critical_by_null": critical, "global_critical_value": max(critical.values())}
    return {**body, "calibration_sha256": _canonical_sha(body)}


def validate_calibration(calibration: Mapping[str, Any], rows: Sequence[TrustedSummary]) -> dict[str, Any]:
    rebuilt = calibration_result(rows)
    _require(dict(calibration) == rebuilt, "calibration statistics or critical values differ from authenticated records")
    return rebuilt


def evaluate_power(
    calibration: Mapping[str, Any],
    calibration_rows: Sequence[TrustedSummary],
    evaluation_rows: Sequence[TrustedSummary],
    global_rows: Sequence[TrustedSummary],
    *,
    expected_global_keys: set[tuple[str, str, int, str]] | None = None,
) -> dict[str, Any]:
    """Evaluate only after authenticating the exact calibration and global inventory."""
    authenticated_calibration = validate_calibration(calibration, calibration_rows)
    study = validate_global_study_manifest(global_rows, expected_keys=expected_global_keys)
    expected_evaluation = {(DGP, index) for DGP in ALL_DGP_IDS for index in EVALUATION_RANGE}
    by_key: dict[tuple[str, int], TrustedSummary] = {}
    for row in evaluation_rows:
        validate_trusted_summary(row)
        _require(row.phase == "evaluation" and row.perturbation_id == "none", "evaluation row phase differs")
        key = (row.DGP_id, row.replication_index)
        _require(key not in by_key, "evaluation row duplicated")
        by_key[key] = row
    _require(set(by_key) == expected_evaluation, "evaluation inventory differs")
    matched_null = dict(zip(ALTERNATIVE_DGP_IDS, NULL_DGP_IDS, strict=True))
    results: dict[str, dict[str, Any]] = {}
    for DGP_id in ALL_DGP_IDS:
        null_id = DGP_id if DGP_id in NULL_DGP_IDS else matched_null[DGP_id]
        center = np.asarray(authenticated_calibration["centers"][null_id])
        scale = np.asarray(authenticated_calibration["scales"][null_id])
        target = EFFECT_SPECS[DGP_id]["target_family"] if DGP_id in ALTERNATIVE_DGP_IDS else None
        rejections = successes = valid = 0
        for index in EVALUATION_RANGE:
            row = by_key[(DGP_id, index)]
            row_valid = row.valid and all(score is not None for score in row.family_scores)
            valid += int(row_valid)
            if row_valid:
                statistic = float(np.max((np.asarray(row.family_scores, dtype=np.float64) - center) / scale))
                rejected = statistic > float(authenticated_calibration["global_critical_value"])
            else:
                rejected = DGP_id in NULL_DGP_IDS
            rejections += int(rejected)
            successes += int(rejected and row.frozen_family_id == target) if target else 0
        results[DGP_id] = {"valid": valid, "trials": len(EVALUATION_RANGE), "global_rejections": rejections, "target_family": target, "target_family_successes": successes if target else None}
    body = {"schema": "strategic-v11-power-v3-evaluation:v1", "calibration_sha256": authenticated_calibration["calibration_sha256"], "study_manifest_sha256": study["study_manifest_sha256"], "DGP_results": results, "authority": False}
    return {**body, "evaluation_sha256": _canonical_sha(body)}


def expected_study_keys() -> set[tuple[str, str, int, str]]:
    keys = {(DGP, "calibration", index, "none") for DGP in ALL_DGP_IDS for index in CALIBRATION_RANGE}
    keys |= {(DGP, "evaluation", index, "none") for DGP in ALL_DGP_IDS for index in EVALUATION_RANGE}
    keys |= {(DGP, "stability_perturbation", index, perturbation) for DGP in ALL_DGP_IDS for perturbation in PERTURBATION_IDS for index in STABILITY_RANGE}
    _require(len(keys) == TOTAL_REPLAYS, "frozen study inventory is not 112k")
    return keys


def validate_global_study_manifest(rows: Sequence[TrustedSummary], *, expected_keys: set[tuple[str, str, int, str]] | None = None) -> dict[str, Any]:
    expected = expected_study_keys() if expected_keys is None else expected_keys
    _require(len(rows) == len(expected), "global study row count differs")
    actual: set[tuple[str, str, int, str]] = set(); identities: set[str] = set(); digests: set[str] = set()
    for row in rows:
        validate_trusted_summary(row)
        key = (row.DGP_id, row.phase, row.replication_index, row.perturbation_id)
        _require(key not in actual and row.replay_identity_sha256 not in identities and row.complete_executor_replay_sha256 not in digests, "global replay provenance reused")
        actual.add(key); identities.add(row.replay_identity_sha256); digests.add(row.complete_executor_replay_sha256)
        is_stability_base = row.phase == "calibration" and row.replication_index in STABILITY_RANGE
        if (is_stability_base or row.phase == "stability_perturbation") and row.valid:
            _require(all(scores is not None and len(scores) == 3 for scores in row.outer_fold_scores), "stability base/perturbation fold paths incomplete")
    _require(actual == expected, "global DGP/phase/replication/perturbation provenance differs")
    body = {"schema": "strategic-v11-power-v3-global-study-manifest:v1", "row_count": len(rows), "ordered_summary_sha256": sorted(row.summary_sha256 for row in rows)}
    return {**body, "study_manifest_sha256": _canonical_sha(body)}


class CheckpointSigner(Protocol):
    key_id: str
    def sign(self, payload: bytes) -> str: ...
    def verify(self, payload: bytes, signature: str) -> bool: ...


class HMACCheckpointSigner:
    def __init__(self, key: bytes, key_id: str = "injected-test-key") -> None:
        _require(len(key) >= 32, "checkpoint signer key too short")
        self._key = bytes(key); self.key_id = key_id
    def sign(self, payload: bytes) -> str:
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()
    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


def append_checkpoint_event(history: Sequence[Mapping[str, Any]], event: Mapping[str, Any], signer: CheckpointSigner) -> list[dict[str, Any]]:
    previous = "0" * 64 if not history else str(history[-1]["event_sha256"])
    body = {"schema": "strategic-v11-power-v3-checkpoint-event:v1", "sequence": len(history), "previous_event_sha256": previous, "signer_key_id": signer.key_id, "event": dict(event)}
    digest = _canonical_sha(body); signed = {**body, "event_sha256": digest, "signature": signer.sign(bytes.fromhex(digest))}
    result = [dict(item) for item in history] + [signed]
    validate_checkpoint_history(result, signer)
    return result


def validate_checkpoint_history(history: Sequence[Mapping[str, Any]], signer: CheckpointSigner) -> list[dict[str, Any]]:
    previous = "0" * 64; records: set[tuple[str, str, int]] = set()
    for index, item in enumerate(history):
        body = {key: item[key] for key in ("schema", "sequence", "previous_event_sha256", "signer_key_id", "event")}
        digest = _canonical_sha(body)
        _require(item["sequence"] == index and item["previous_event_sha256"] == previous and item["event_sha256"] == digest, "checkpoint hash chain differs")
        _require(item["signer_key_id"] == signer.key_id and signer.verify(bytes.fromhex(digest), str(item["signature"])), "checkpoint signature differs")
        event = item["event"]
        if event.get("kind") == "record":
            row = CapacityRecord(**event["record"])
            identity = make_replay_identity(row.DGP_id, "capacity", row.replication_index)
            _require(row.replay_identity_sha256 == identity.replay_identity_sha256, "checkpoint record identity differs")
            key = (row.backend, row.DGP_id, row.replication_index)
            _require(key not in records, "checkpoint record duplicate")
            records.add(key)
        previous = digest
    return [dict(item) for item in history]


def capacity_metrics(history: Sequence[Mapping[str, Any]], signer: CheckpointSigner) -> dict[str, Any]:
    checked = validate_checkpoint_history(history, signer)
    records = [CapacityRecord(**item["event"]["record"]) for item in checked if item["event"].get("kind") == "record"]
    sessions = [item["event"] for item in checked if item["event"].get("kind") == "session"]
    _require(sessions and all(float(item["wall_seconds"]) >= 0 and float(item["CPU_seconds"]) >= 0 for item in sessions), "restart session metrics missing")
    worker_status = {str(row.worker_pid): row.worker_process_exit_status for row in records if row.backend == "process"}
    worker_rss = {str(row.worker_pid): max(candidate.worker_peak_RSS_bytes for candidate in records if candidate.worker_pid == row.worker_pid) for row in records if row.backend == "process"}
    return {"schema": "strategic-v11-power-v3-capacity-metrics:v1", "restart_count": max(0, len(sessions) - 1), "total_wall_seconds_across_restarts": sum(float(item["wall_seconds"]) for item in sessions), "total_CPU_seconds_across_restarts": sum(float(item["CPU_seconds"]) for item in sessions), "worker_peak_RSS_bytes_by_pid": worker_rss, "worker_process_exit_status_by_pid": worker_status, "all_worker_exits_successful": all(value == 0 for value in worker_status.values()), "record_count": len(records), "capacity_conclusion": None, "power_conclusion": None, "full_execution_authorized": False}


def validate_capacity_review_gate(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Validate pinned review data only; no review Python is imported or executed."""
    pin = os.getenv(REVIEW_SHA_ENV, "")
    _require(len(pin) == 64 and all(char in "0123456789abcdef" for char in pin), "trusted v3 review pin absent")
    path = repo_root / FUTURE_REVIEW_PATH
    _require(path.is_file() and not path.is_symlink(), "exact v3 review missing or unsafe")
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == pin, "v3 review release pin differs")
    review = strict_json_loads(raw)
    _require(review.get("artifact") == "stage4_strategic_v11_low_data_power_protocol_v3_independent_review", "review identity differs")
    _require(review.get("severity_counts", {}).get("P0") == 0 and review.get("severity_counts", {}).get("P1") == 0, "blocking v3 review findings remain")
    verdict = review.get("verdict", {})
    _require(verdict.get("exact_package_accepted") is True and verdict.get("capacity_pilot_execution_authorized") is True, "capacity pilot not accepted")
    _require(verdict.get("full_112000_replay_execution_authorized") is False, "review unexpectedly opened full execution")
    bindings = review.get("bindings", {})
    expected = {"protocol": PROTOCOL_PATH, "implementation": Path("services/api/app/fund_policy/strategic_v11_low_data_power_v3.py"), "tests": Path("services/api/tests/test_strategic_v11_low_data_power_v3.py")}
    _require(set(bindings) == set(expected), "review binding inventory differs")
    for name, relative in expected.items():
        target = repo_root / relative
        _require(bindings[name].get("path") == str(relative) and bindings[name].get("sha256") == _sha(target), f"review binding differs: {name}")
    return review


def run_capacity_pilot(*args: Any, **kwargs: Any) -> None:
    """Remain closed until exact independent review; the pilot is deliberately not run here."""
    repo_root = kwargs.get("repo_root", REPO_ROOT)
    load_and_validate_protocol(repo_root=repo_root)
    validate_capacity_review_gate(repo_root=repo_root)
    raise StrategicV11PowerV3Error("capacity runner requires a separately reviewed execution release; pilot not run")


__all__ = [
    "ADDITIONAL_STABILITY_REPLAYS", "ALL_DGP_IDS", "ALTERNATIVE_DGP_IDS", "CALIBRATION_RANGE",
    "CANONICAL_PROTOCOL_SHA256", "CapacityRecord", "CheckpointSigner", "EFFECT_SPECS",
    "EVALUATION_RANGE", "FUTURE_REVIEW_PATH", "HMACCheckpointSigner", "MANDATORY_BASE_REPLAYS",
    "NULL_DGP_IDS", "ORACLE_MARGIN", "PERTURBATION_IDS", "PROTOCOL_PATH", "REVIEW_SHA_ENV",
    "ReplayIdentity", "STABILITY_RANGE", "StrategicV11PowerV3Error", "TOTAL_REPLAYS", "TrustedSummary",
    "analytic_moments", "append_checkpoint_event", "calibration_result", "capacity_metrics",
    "evaluate_power", "expected_study_keys", "load_and_validate_protocol", "make_replay_identity", "population_oracle",
    "run_capacity_pilot", "solve_effect_boundary", "strict_json_loads", "trusted_executor_manifest",
    "trusted_summary_from_result", "validate_calibration", "validate_capacity_review_gate",
    "validate_checkpoint_history", "validate_global_study_manifest", "validate_trusted_summary",
]
