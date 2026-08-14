"""Results-blind joint inference primitives for synthetic active-policy trials."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import itertools
import json
import math
from pathlib import Path
from statistics import NormalDist
from typing import Any, Mapping, Sequence

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-joint-inference-prereg-v1-2026-08-08.json"
TRIAL_IDS = (
    "defensive__trend_vs_static",
    "balanced__trend_vs_static",
    "growth__trend_vs_static",
    "aggressive__trend_vs_static",
    "maximum_liquid_growth__trend_vs_static",
)
METRIC_IDS = (
    "real_return_noninferiority",
    "maximum_drawdown_superiority",
    "expected_shortfall_superiority",
)
HYPOTHESIS_IDS = tuple(f"{trial_id}::{metric_id}" for trial_id in TRIAL_IDS for metric_id in METRIC_IDS)
FOLD_IDS = ("fold_01", "fold_02", "fold_03", "fold_04", "fold_05")
REGIME_IDS = ("growth", "inflation", "deflation", "crisis")
RETURN_SEMANTICS = "EUR_real_total_return_net_of_product_trading_cost_and_provisional_NL_tax_measurement"
ALPHA = 0.05
RESAMPLES = 1999
EXPECTED_BLOCK_LENGTH = 12
MINIMUM_MONTHS = 120
SEED_DOMAIN = "stage4-active-joint-inference-v1|2026-08-08|stationary-bootstrap|"
CHALLENGER_RULE_SHA256 = "c8e416024f5f20d8cd294198e72e8f8cf9688e19cd9764c6f169fefa7d20432b"
REFERENCE_RULE_SHA256 = "20fb54649491dd586f1f45184e463f6bdcd091dbd624ab5d0dfffc7efcbb8c9c"
MARGINS = np.array((-0.005, 0.03, 0.10) * len(TRIAL_IDS), dtype=float)
AUTHORITY = {
    "synthetic_executor_testing_authorized": True,
    "real_outcome_access_authorized": False,
    "historical_backtest_execution_authorized": False,
    "optimizer_execution_authorized": False,
    "empirical_winner_selection_authorized": False,
    "owner_consideration_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class ActiveJointInferenceError(ValueError):
    """Raised when a protocol or synthetic fixture fails closed."""


@dataclass(frozen=True)
class SyntheticTrial:
    trial_id: str
    active_returns: Sequence[float]
    reference_returns: Sequence[float]
    fold_ids: Sequence[str]
    regime_ids: Sequence[str]
    return_semantics: str = RETURN_SEMANTICS
    source_kind: str = "synthetic_in_memory_fixture"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ActiveJointInferenceError(message)


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    _require(len(raw) <= 100_000, "protocol exceeds byte limit")

    def reject_constant(value: str) -> None:
        raise ActiveJointInferenceError(f"non-finite JSON constant: {value}")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        parsed = json.loads(raw.decode("ascii"), parse_constant=reject_constant, object_pairs_hook=object_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActiveJointInferenceError("protocol must be strict ASCII JSON") from exc
    _require(isinstance(parsed, dict), "protocol JSON object required")
    return parsed


def validate_protocol(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    expected_top = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings",
        "results_blind_boundary", "complete_trial_ledger", "complete_hypothesis_family",
        "input_and_matched_risk_validity", "metric_operators", "resampling_and_multiplicity",
        "seed_derivation", "economic_and_stability_admission", "overfitting_diagnostics",
        "prospective_shadow_gate", "failure_semantics", "authority",
    }
    _require(set(payload) == expected_top, "protocol schema differs")
    _require(
        (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"])
        == ("1.0", "stage4_active_joint_inference_prereg_v1", "2026-08-08", "pilot_project_owner_personal_fund"),
        "protocol identity differs",
    )
    _require(payload["authority"] == AUTHORITY, "authority differs")
    boundary = payload["results_blind_boundary"]
    _require(boundary["synthetic_in_memory_arrays_only"] is True, "synthetic boundary differs")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_in_memory_arrays_only"), "results boundary opened")
    ledger = payload["complete_trial_ledger"]
    _require(tuple(ledger["ordered_trial_ids"]) == TRIAL_IDS, "trial ledger differs")
    _require(ledger["closed_before_outcome_access"] is True, "trial ledger is not closed")
    _require(ledger["post_hoc_trial_addition_deletion_substitution_or_aliasing_prohibited"] is True, "post-hoc trials opened")
    family = payload["complete_hypothesis_family"]
    _require(tuple(family["ordered_metric_ids_per_trial"]) == METRIC_IDS and family["family_size"] == len(HYPOTHESIS_IDS), "hypothesis family differs")
    validity = payload["input_and_matched_risk_validity"]
    _require(validity["minimum_complete_months"] == MINIMUM_MONTHS, "minimum history differs")
    _require(tuple(validity["required_fold_ids"]) == FOLD_IDS and tuple(validity["required_regime_ids"]) == REGIME_IDS, "label ledger differs")
    resampling = payload["resampling_and_multiplicity"]
    _require(resampling["method"] == "Romano_Wolf_stepdown_maxT_one_sided", "FWER method differs")
    _require(resampling["familywise_alpha"] == ALPHA and resampling["resamples"] == RESAMPLES, "FWER constants differ")
    _require(resampling["expected_block_length_months"] == EXPECTED_BLOCK_LENGTH, "bootstrap block length differs")
    seed = payload["seed_derivation"]
    _require(seed["domain"] == SEED_DOMAIN and seed["caller_seed_or_stream_override_permitted"] is False, "seed policy differs")
    diagnostics = payload["overfitting_diagnostics"]
    _require(diagnostics["deflated_Sharpe"]["minimum_probability"] == 0.95, "deflated Sharpe gate differs")
    _require(diagnostics["probability_of_backtest_overfitting"]["maximum_PBO"] == 0.25, "PBO gate differs")
    shadow = payload["prospective_shadow_gate"]
    _require(shadow["challenger_rule_identity_sha256"] == CHALLENGER_RULE_SHA256, "challenger rule identity differs")
    _require(shadow["reference_rule_identity_sha256"] == REFERENCE_RULE_SHA256, "reference rule identity differs")
    _require(shadow["shadow_pass_grants_capital_authority"] is False, "shadow authority opened")
    return {
        "valid": True,
        "trial_count": len(TRIAL_IDS),
        "hypothesis_count": len(HYPOTHESIS_IDS),
        "familywise_alpha": ALPHA,
        "resamples": RESAMPLES,
        **AUTHORITY,
    }


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(path.is_file() and not path.is_symlink(), "protocol must be a regular non-symlink file")
    payload = _strict_json(path.read_bytes())
    for binding in payload.get("bindings", {}).values():
        _require(set(binding) == {"path", "sha256"}, "binding schema differs")
        candidate = repo_root / binding["path"]
        target = candidate.resolve()
        _require(target.is_relative_to(repo_root.resolve()), "binding escapes repository")
        _require(candidate.is_file() and not candidate.is_symlink(), "binding must be a regular non-symlink file")
        _require(hashlib.sha256(target.read_bytes()).hexdigest() == binding["sha256"], "bound artifact differs")
    return validate_protocol(payload)


def _as_returns(values: Sequence[float], name: str) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    _require(array.ndim == 1 and len(array) >= MINIMUM_MONTHS, f"{name} requires at least {MINIMUM_MONTHS} rows")
    _require(np.all(np.isfinite(array)) and np.all(array > -1.0), f"{name} contains missing, non-finite, or ruin returns")
    return np.ascontiguousarray(array, dtype=">f8")


def _validate_trials(trials: Sequence[SyntheticTrial]) -> tuple[tuple[SyntheticTrial, np.ndarray, np.ndarray], ...]:
    _require(type(trials) in {list, tuple}, "trials must be an ordered list or tuple")
    _require(tuple(trial.trial_id for trial in trials) == TRIAL_IDS, "complete ordered trial ledger required; post-hoc changes prohibited")
    prepared = []
    expected_labels: tuple[tuple[str, ...], tuple[str, ...]] | None = None
    expected_n: int | None = None
    for trial in trials:
        _require(trial.source_kind == "synthetic_in_memory_fixture", f"{trial.trial_id} is not synthetic")
        _require(trial.return_semantics == RETURN_SEMANTICS, f"{trial.trial_id} return semantics differ")
        active = _as_returns(trial.active_returns, f"{trial.trial_id} active")
        reference = _as_returns(trial.reference_returns, f"{trial.trial_id} reference")
        _require(len(active) == len(reference), f"{trial.trial_id} arm lengths differ")
        folds, regimes = tuple(trial.fold_ids), tuple(trial.regime_ids)
        _require(len(folds) == len(active) == len(regimes), f"{trial.trial_id} labels differ in length")
        _require(set(folds) == set(FOLD_IDS) and all(fold in FOLD_IDS for fold in folds), f"{trial.trial_id} fold ledger differs")
        _require(set(regimes) == set(REGIME_IDS) and all(regime in REGIME_IDS for regime in regimes), f"{trial.trial_id} regime ledger differs")
        labels = (folds, regimes)
        if expected_labels is None:
            expected_labels, expected_n = labels, len(active)
        _require(labels == expected_labels and len(active) == expected_n, "all trials must share synchronized rows and labels")
        prepared.append((trial, active.astype(float), reference.astype(float)))
    return tuple(prepared)


def fixture_digest(trials: Sequence[SyntheticTrial]) -> str:
    prepared = _validate_trials(trials)
    digest = hashlib.sha256()
    for trial, active, reference in prepared:
        for value in (trial.trial_id, trial.return_semantics, trial.source_kind):
            encoded = value.encode("utf-8")
            digest.update(len(encoded).to_bytes(4, "big")); digest.update(encoded)
        digest.update(active.astype(">f8", copy=False).tobytes())
        digest.update(reference.astype(">f8", copy=False).tobytes())
        for labels in (trial.fold_ids, trial.regime_ids):
            for label in labels:
                encoded = label.encode("utf-8")
                digest.update(len(encoded).to_bytes(4, "big")); digest.update(encoded)
    return digest.hexdigest()


def derive_seed(fixture_sha256: str) -> int:
    _require(len(fixture_sha256) == 64 and all(char in "0123456789abcdef" for char in fixture_sha256), "fixture digest must be lowercase SHA-256")
    digest = hashlib.sha256(f"{SEED_DOMAIN}{fixture_sha256}".encode("ascii")).digest()
    return int.from_bytes(digest[:16], "big", signed=False)


def stationary_bootstrap_indices(n: int, *, generator: np.random.Generator) -> np.ndarray:
    _require(type(n) is int and n >= MINIMUM_MONTHS, "bootstrap row count differs")
    indices = np.empty(n, dtype=np.int64)
    indices[0] = generator.integers(0, n)
    restarts = generator.random(n - 1) < (1.0 / EXPECTED_BLOCK_LENGTH)
    starts = generator.integers(0, n, size=n - 1)
    for position in range(1, n):
        indices[position] = starts[position - 1] if restarts[position - 1] else (indices[position - 1] + 1) % n
    return indices


def _annualized_geometric(returns: np.ndarray) -> float:
    return float(math.expm1(12.0 * float(np.log1p(returns).mean())))


def _maximum_drawdown(returns: np.ndarray) -> float:
    wealth = np.concatenate(([1.0], np.cumprod(1.0 + returns)))
    return float(np.max(1.0 - wealth / np.maximum.accumulate(wealth)))


def _expected_shortfall(returns: np.ndarray) -> float:
    count = max(1, math.ceil(0.05 * len(returns)))
    return max(0.0, -float(np.partition(returns, count - 1)[:count].mean()))


def _estimates(active: np.ndarray, reference: np.ndarray) -> tuple[float, float, float]:
    reference_es = _expected_shortfall(reference)
    if not math.isfinite(reference_es) or reference_es <= 0.0:
        raise ActiveJointInferenceError("reference expected shortfall is zero or non-finite")
    return (
        _annualized_geometric(active) - _annualized_geometric(reference),
        _maximum_drawdown(reference) - _maximum_drawdown(active),
        (reference_es - _expected_shortfall(active)) / reference_es,
    )


def _validity(prepared: tuple[tuple[SyntheticTrial, np.ndarray, np.ndarray], ...]) -> tuple[bool, list[dict[str, Any]]]:
    rows = []
    valid = True
    for trial, active, reference in prepared:
        active_vol = float(np.std(active, ddof=1) * math.sqrt(12.0))
        reference_vol = float(np.std(reference, ddof=1) * math.sqrt(12.0))
        mismatch = abs(active_vol - reference_vol)
        try:
            estimates = _estimates(active, reference)
            fold_metrics = [
                _estimates(active[np.asarray(trial.fold_ids) == fold_id], reference[np.asarray(trial.fold_ids) == fold_id])
                for fold_id in FOLD_IDS
            ]
            metric_valid = all(math.isfinite(value) for value in estimates) and all(
                math.isfinite(value) for fold_estimates in fold_metrics for value in fold_estimates
            )
        except ActiveJointInferenceError:
            estimates, metric_valid = (math.nan, math.nan, math.nan), False
        trial_valid = metric_valid and mismatch <= 0.005
        valid &= trial_valid
        rows.append({
            "trial_id": trial.trial_id, "active_volatility": active_vol,
            "reference_volatility": reference_vol, "absolute_mismatch": mismatch,
            "metric_valid": metric_valid, "matched_risk_valid": trial_valid,
            "estimates": dict(zip(METRIC_IDS, estimates)),
        })
    return valid, rows


def _romano_wolf(observed: np.ndarray, bootstraps: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    standard_errors = np.std(bootstraps, axis=0, ddof=1)
    _require(np.all(np.isfinite(standard_errors)) and np.all(standard_errors > 0.0), "bootstrap standard error is zero or non-finite")
    observed_t = (observed - MARGINS) / standard_errors
    centered_t = (bootstraps - observed) / standard_errors
    order = np.lexsort((np.arange(len(observed_t)), -observed_t))
    adjusted = np.empty(len(observed_t), dtype=float)
    running = 0.0
    for position, hypothesis_index in enumerate(order):
        remaining = order[position:]
        maxima = np.max(centered_t[:, remaining], axis=1)
        raw = (1.0 + float(np.count_nonzero(maxima >= observed_t[hypothesis_index]))) / (RESAMPLES + 1.0)
        running = max(running, raw)
        adjusted[hypothesis_index] = running
    return adjusted, observed_t, standard_errors


def _sharpe(values: np.ndarray) -> float:
    standard_deviation = float(np.std(values, ddof=0))
    return math.nan if standard_deviation <= 0.0 else float(math.sqrt(12.0) * np.mean(values) / standard_deviation)


def _deflated_sharpe(values: np.ndarray) -> float:
    n = len(values)
    mean = float(np.mean(values)); centered = values - mean
    standard_deviation = float(np.std(values, ddof=0))
    if standard_deviation <= 0.0:
        return math.nan
    skew = float(np.mean(centered ** 3) / standard_deviation ** 3)
    kurtosis = float(np.mean(centered ** 4) / standard_deviation ** 4)
    sharpe = _sharpe(values)
    trials = len(TRIAL_IDS)
    euler = 0.5772156649015329
    expected_max = (1.0 - euler) * NormalDist().inv_cdf(1.0 - 1.0 / trials) + euler * NormalDist().inv_cdf(1.0 - 1.0 / (trials * math.e))
    variance = (1.0 - skew * sharpe + ((kurtosis - 1.0) / 4.0) * sharpe * sharpe) / (n - 1.0)
    if not math.isfinite(variance) or variance <= 0.0:
        return math.nan
    return NormalDist().cdf((sharpe - expected_max) / math.sqrt(variance))


def _pbo(differentials: np.ndarray) -> float:
    blocks = np.array_split(np.arange(differentials.shape[1]), 8)
    failures = 0
    splits = 0
    all_trials = np.arange(len(TRIAL_IDS))
    for training_blocks in itertools.combinations(range(8), 4):
        training_set = set(training_blocks)
        train_indices = np.concatenate([blocks[index] for index in range(8) if index in training_set])
        test_indices = np.concatenate([blocks[index] for index in range(8) if index not in training_set])
        train_scores = np.array([_sharpe(row[train_indices]) for row in differentials])
        test_scores = np.array([_sharpe(row[test_indices]) for row in differentials])
        if not np.all(np.isfinite(train_scores)) or not np.all(np.isfinite(test_scores)):
            return math.nan
        selected = int(np.argmax(train_scores))
        less = float(np.count_nonzero(test_scores < test_scores[selected]))
        equal = float(np.count_nonzero(test_scores == test_scores[selected]))
        rank = less + (equal + 1.0) / 2.0
        relative_rank = rank / (len(all_trials) + 1.0)
        logit = math.log(relative_rank / (1.0 - relative_rank))
        failures += int(logit <= 0.0)
        splits += 1
    return failures / splits


def _stability(trial: SyntheticTrial, active: np.ndarray, reference: np.ndarray) -> dict[str, Any]:
    fold_passes = []
    for fold_id in FOLD_IDS:
        mask = np.asarray(trial.fold_ids) == fold_id
        estimates = _estimates(active[mask], reference[mask])
        fold_passes.append(estimates[0] >= -0.005 and (estimates[1] >= 0.03 or estimates[2] >= 0.10))
    fold_rate = sum(fold_passes) / len(fold_passes)
    downside_benefit = np.maximum(0.0, np.maximum(0.0, -reference) - np.maximum(0.0, -active))
    regime_benefits = [float(np.sum(downside_benefit[np.asarray(trial.regime_ids) == regime])) for regime in REGIME_IDS]
    total = sum(regime_benefits)
    concentration = math.inf if total <= 0.0 else max(regime_benefits) / total
    return {
        "fold_passes": dict(zip(FOLD_IDS, fold_passes)), "fold_pass_rate": fold_rate,
        "regime_positive_downside_benefit": dict(zip(REGIME_IDS, regime_benefits)),
        "maximum_single_regime_share": concentration,
        "passed": fold_rate >= 0.60 and concentration <= 0.50,
    }


def execute_synthetic(trials: Sequence[SyntheticTrial]) -> Mapping[str, Any]:
    """Execute the frozen family on complete synthetic in-memory observations only."""
    prepared = _validate_trials(trials)
    digest = fixture_digest(trials)
    seed = derive_seed(digest)
    valid, validity_rows = _validity(prepared)
    base = {
        "fixture_sha256": digest, "seed": seed, "familywise_alpha": ALPHA,
        "resamples": RESAMPLES, "hypothesis_ids": HYPOTHESIS_IDS, "authority": dict(AUTHORITY),
    }
    if not valid:
        return {**base, "status": "family_invalid_no_inference", "validity": validity_rows, "trial_results": [], "shadow_candidates": []}

    observed = np.array([value for row in validity_rows for value in row["estimates"].values()], dtype=float)
    generator = np.random.Generator(np.random.PCG64DXSM(seed))
    bootstraps = np.empty((RESAMPLES, len(HYPOTHESIS_IDS)), dtype=float)
    for replication in range(RESAMPLES):
        indices = stationary_bootstrap_indices(len(prepared[0][1]), generator=generator)
        bootstraps[replication] = np.array([
            value for _, active, reference in prepared for value in _estimates(active[indices], reference[indices])
        ])
    try:
        adjusted_p, observed_t, standard_errors = _romano_wolf(observed, bootstraps)
        differentials = np.stack([active - reference for _, active, reference in prepared])
        dsr = np.array([_deflated_sharpe(row) for row in differentials])
        pbo = _pbo(differentials)
        _require(np.all(np.isfinite(dsr)) and math.isfinite(pbo), "overfitting diagnostic is non-finite")
    except (ActiveJointInferenceError, FloatingPointError, OverflowError, ValueError):
        return {**base, "status": "inference_failed", "validity": validity_rows, "trial_results": [], "shadow_candidates": []}

    trial_results = []
    shadow_candidates = []
    for index, (trial, active, reference) in enumerate(prepared):
        start = index * len(METRIC_IDS); stop = start + len(METRIC_IDS)
        estimates = observed[start:stop]; p_values = adjusted_p[start:stop]
        economic = bool(estimates[0] >= -0.005 and (estimates[1] >= 0.03 or estimates[2] >= 0.10))
        fwer = bool(p_values[0] <= ALPHA and (p_values[1] <= ALPHA or p_values[2] <= ALPHA))
        stability = _stability(trial, active, reference)
        diagnostics = bool(dsr[index] >= 0.95 and pbo <= 0.25)
        passed = economic and fwer and stability["passed"] and diagnostics
        status = "shadow_candidate_only" if passed else "not_shadow_eligible"
        if passed:
            shadow_candidates.append(trial.trial_id)
        trial_results.append({
            "trial_id": trial.trial_id, "status": status,
            "estimates": dict(zip(METRIC_IDS, estimates.tolist())),
            "standard_errors": dict(zip(METRIC_IDS, standard_errors[start:stop].tolist())),
            "observed_studentized_statistics": dict(zip(METRIC_IDS, observed_t[start:stop].tolist())),
            "Romano_Wolf_adjusted_p_values": dict(zip(METRIC_IDS, p_values.tolist())),
            "economic_gate_passed": economic, "FWER_gate_passed": fwer,
            "stability": stability, "deflated_Sharpe_probability": float(dsr[index]),
            "family_PBO": float(pbo), "diagnostic_gate_passed": diagnostics,
            "capital_authority_granted": False,
        })
    return {
        **base, "status": "complete_synthetic_research_only", "validity": validity_rows,
        "trial_results": trial_results, "shadow_candidates": shadow_candidates,
        "prospective_shadow_required": bool(shadow_candidates), "capital_authority_granted": False,
    }


def evaluate_prospective_shadow_synthetic(
    trial: SyntheticTrial,
    *,
    historically_selected_trial_id: str,
    challenger_rule_sha256: str,
    reference_rule_sha256: str,
) -> Mapping[str, Any]:
    """Evaluate a fixed 12+ month synthetic shadow path without granting authority."""
    _require(historically_selected_trial_id in TRIAL_IDS, "historical selection is outside the trial ledger")
    _require(trial.trial_id == historically_selected_trial_id, "shadow trial substitution prohibited")
    _require(challenger_rule_sha256 == CHALLENGER_RULE_SHA256, "shadow challenger rule changed")
    _require(reference_rule_sha256 == REFERENCE_RULE_SHA256, "shadow reference rule changed")
    _require(trial.source_kind == "synthetic_in_memory_fixture" and trial.return_semantics == RETURN_SEMANTICS, "shadow input boundary differs")
    active = np.asarray(trial.active_returns, dtype=float); reference = np.asarray(trial.reference_returns, dtype=float)
    _require(active.ndim == reference.ndim == 1 and len(active) == len(reference) >= 12, "shadow requires at least 12 complete months")
    _require(np.all(np.isfinite(active)) and np.all(np.isfinite(reference)) and np.all(active > -1.0) and np.all(reference > -1.0), "shadow rows invalid")
    mismatch = abs(float(np.std(active, ddof=1) - np.std(reference, ddof=1))) * math.sqrt(12.0)
    estimates = _estimates(active, reference)
    passed = mismatch <= 0.005 and estimates[0] >= -0.005 and (estimates[1] >= 0.03 or estimates[2] >= 0.10)
    return {
        "trial_id": trial.trial_id, "status": "shadow_pass_pending_independent_review_and_owner_acceptance" if passed else "shadow_failed",
        "months": len(active), "absolute_volatility_mismatch": mismatch,
        "challenger_rule_sha256": challenger_rule_sha256, "reference_rule_sha256": reference_rule_sha256,
        "estimates": dict(zip(METRIC_IDS, estimates)), "capital_authority_granted": False,
        "orders_authorized": False, "trades_authorized": False,
    }


__all__ = [
    "ALPHA", "AUTHORITY", "ActiveJointInferenceError", "CHALLENGER_RULE_SHA256", "DEFAULT_PATH", "FOLD_IDS", "HYPOTHESIS_IDS",
    "METRIC_IDS", "REGIME_IDS", "RESAMPLES", "RETURN_SEMANTICS", "SyntheticTrial", "TRIAL_IDS",
    "REFERENCE_RULE_SHA256", "derive_seed", "evaluate_prospective_shadow_synthetic", "execute_synthetic", "fixture_digest",
    "load_and_validate", "stationary_bootstrap_indices", "validate_protocol",
]
