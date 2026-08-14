"""Joint inference that admits only complete adapter-sealed synthetic trials."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.fund_policy import active_joint_inference_v1 as kernel
from app.fund_policy import active_return_lineage_v1 as lineage


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-joint-inference-prereg-v2-2026-08-08.json"
ARTIFACT_SHA256 = "2fd2322b71b94b0e9b99e74a540498018f40868e95a800ed3c53d7af5cb109d3"
KERNEL_IMPLEMENTATION_SHA256 = "9dc0f692d09cfc5a21f0488960678e9cea5335addbc88993b6259bcc150d5363"
KERNEL_PROTOCOL_SHA256 = "fb67fa5c915c60b1d8dddf5fb483f840a8bd78bd819fac666e98b323fd1df464"
LINEAGE_PROTOCOL_SHA256 = "e0901194a3338ea40e1cbc88332203d9a16aea815bbcaa8b08d8e728baf828d3"
TRIAL_IDS = lineage.TRIAL_IDS
METRIC_IDS = kernel.METRIC_IDS
HYPOTHESIS_IDS = tuple(f"{trial_id}::{metric_id}" for trial_id in TRIAL_IDS for metric_id in METRIC_IDS)
FOLD_IDS = lineage.FOLD_IDS
REGIME_IDS = lineage.REGIME_IDS
RETURN_SEMANTICS = lineage.RETURN_SEMANTICS
ALPHA = kernel.ALPHA
RESAMPLES = kernel.RESAMPLES
EXPECTED_BLOCK_LENGTH = kernel.EXPECTED_BLOCK_LENGTH
MINIMUM_MONTHS = lineage.MINIMUM_MONTHS
SEED_DOMAIN = "stage4-active-joint-inference-v2|2026-08-08|sealed-family|"
AUTHORITY = {
    "synthetic_sealed_inference_authorized": True,
    "real_outcomes_present": False,
    "real_outcome_access_authorized": False,
    "real_outcome_computation_authorized": False,
    "historical_backtest_execution_authorized": False,
    "optimizer_execution_authorized": False,
    "empirical_winner_selection_authorized": False,
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_authority": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class ActiveJointInferenceV2Error(ValueError):
    """Raised when a sealed family or protocol fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ActiveJointInferenceV2Error(message)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _assert_kernel() -> None:
    implementation = Path(kernel.__file__)
    _require(hashlib.sha256(implementation.read_bytes()).hexdigest() == KERNEL_IMPLEMENTATION_SHA256, "statistical kernel implementation differs")
    _require(hashlib.sha256(kernel.DEFAULT_PATH.read_bytes()).hexdigest() == KERNEL_PROTOCOL_SHA256, "statistical kernel protocol differs")
    _require(kernel.TRIAL_IDS == TRIAL_IDS, "kernel trial ledger differs")
    _require(kernel.METRIC_IDS == METRIC_IDS and kernel.HYPOTHESIS_IDS == HYPOTHESIS_IDS, "kernel hypothesis family differs")
    _require(kernel.FOLD_IDS == FOLD_IDS and kernel.REGIME_IDS == REGIME_IDS, "kernel labels differ")
    _require((kernel.ALPHA, kernel.RESAMPLES, kernel.EXPECTED_BLOCK_LENGTH, kernel.MINIMUM_MONTHS) == (0.05, 1999, 12, 120), "kernel inference constants differ")
    _require(kernel.MARGINS.tolist() == [-0.005, 0.03, 0.10] * 5, "kernel economic margins differ")
    _require(kernel.AUTHORITY["real_outcome_access_authorized"] is False, "kernel real outcome boundary opened")
    _require(all(kernel.AUTHORITY[key] is False for key in kernel.AUTHORITY if key != "synthetic_executor_testing_authorized"), "kernel authority exceeds ceiling")


def _validate_family(
    artifacts: Sequence[lineage.SealedTrialArtifact],
) -> tuple[lineage.SealedTrialArtifact, ...]:
    _require(type(artifacts) in {list, tuple}, "sealed artifacts must be an ordered list or tuple")
    _require(len(artifacts) == len(TRIAL_IDS), "complete exact five-trial family required")
    _require(all(type(item) is lineage.SealedTrialArtifact for item in artifacts), "arbitrary arrays or non-adapter artifacts are prohibited")
    _require(tuple(item.trial_id for item in artifacts) == TRIAL_IDS, "trial IDs are missing, extra, reordered, or substituted")
    _require(tuple(item.anchor_id for item in artifacts) == tuple(row[0] for row in lineage.TRIAL_BINDINGS), "anchor IDs are missing, reordered, or substituted")
    expected_rows: tuple[tuple[str, str, str], ...] | None = None
    for item in artifacts:
        try:
            lineage.validate_sealed_trial(item)
        except lineage.ActiveReturnLineageError as exc:
            raise ActiveJointInferenceV2Error(f"sealed trial rejected: {exc}") from exc
        rows = tuple((row.return_month_end, row.fold_id, row.regime_id) for row in item.rows)
        if expected_rows is None:
            expected_rows = rows
        _require(rows == expected_rows, "all sealed trials must share exact dates, folds, and regimes")
        _require(item.authority == tuple(lineage.AUTHORITY.items()), "adapter authority escalation detected")
    return tuple(artifacts)


def sealed_family_digest(artifacts: Sequence[lineage.SealedTrialArtifact]) -> str:
    prepared = _validate_family(artifacts)
    payload = {
        "domain": SEED_DOMAIN,
        "trial_ids": list(TRIAL_IDS),
        "lineage_sha256": [item.lineage_sha256 for item in prepared],
        "authority": AUTHORITY,
    }
    return hashlib.sha256(_canonical(payload)).hexdigest()


def execute_sealed_family(artifacts: Sequence[lineage.SealedTrialArtifact]) -> Mapping[str, Any]:
    """Run the exact v1 statistical rules on one complete adapter-produced family."""
    _assert_kernel()
    prepared = _validate_family(artifacts)
    family_sha256 = sealed_family_digest(prepared)
    internal_trials = tuple(
        kernel.SyntheticTrial(
            item.trial_id,
            tuple(row.active_return for row in item.rows),
            tuple(row.reference_return for row in item.rows),
            tuple(row.fold_id for row in item.rows),
            tuple(row.regime_id for row in item.rows),
            kernel.RETURN_SEMANTICS,
            "synthetic_in_memory_fixture",
        )
        for item in prepared
    )
    result = dict(kernel.execute_synthetic(internal_trials))
    result.update({
        "sealed_family_sha256": family_sha256,
        "sealed_trial_lineage_sha256": tuple(item.lineage_sha256 for item in prepared),
        "adapter_protocol_sha256": LINEAGE_PROTOCOL_SHA256,
        "active_executor_artifact_sha256": lineage.ACTIVE_EXECUTOR_ARTIFACT_SHA256,
        "static_frontier_artifact_sha256": lineage.STATIC_FRONTIER_ARTIFACT_SHA256,
        "active_rule_sha256": lineage.ACTIVE_RULE_SHA256,
        "reference_rule_sha256": lineage.REFERENCE_RULE_SHA256,
        "cost_identity_sha256": lineage.COST_IDENTITY["sha256"],
        "tax_identity_sha256": lineage.TAX_IDENTITY["sha256"],
        "return_semantics": RETURN_SEMANTICS,
        "authority": dict(AUTHORITY),
        "capital_authority_granted": False,
    })
    return result


def validate_protocol(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings",
        "admissible_input", "complete_trial_ledger", "preserved_joint_rules", "failure_semantics", "authority",
    }
    _require(set(payload) == expected, "joint v2 protocol schema differs")
    _require((payload["schema_version"], payload["artifact"], payload["as_of_date"]) == ("2.0", "stage4_active_joint_inference_prereg_v2", "2026-08-08"), "joint v2 protocol identity differs")
    _require(payload["owner_profile_id"] == "pilot_project_owner_personal_fund", "owner identity differs")
    _require(payload["authority"] == AUTHORITY, "authority differs")
    admissible = payload["admissible_input"]
    _require(admissible["only_exact_type"] == "active_return_lineage_v1.SealedTrialArtifact", "admissible type differs")
    _require(admissible["caller_authored_arrays_ids_hashes_or_source_strings_accepted"] is False, "arbitrary inputs opened")
    _require(admissible["all_row_and_trial_seals_recomputed_before_statistics"] is True, "seal validation differs")
    ledger = payload["complete_trial_ledger"]
    expected_map = [
        {"anchor_id": anchor, "trial_id": trial, "anchor_weight_sha256": digest}
        for anchor, trial, digest in lineage.TRIAL_BINDINGS
    ]
    _require(ledger["ordered_one_to_one_map"] == expected_map and ledger["family_size"] == 5, "complete trial ledger differs")
    rules = payload["preserved_joint_rules"]
    _require(rules == {
        "kernel_implementation_sha256": KERNEL_IMPLEMENTATION_SHA256,
        "hypothesis_count": 15,
        "matched_risk_maximum_absolute_annualized_volatility_mismatch": 0.005,
        "economic_margins_in_metric_order": [-0.005, 0.03, 0.10],
        "Romano_Wolf_method": "stepdown_maxT_one_sided",
        "familywise_alpha": 0.05,
        "resamples": 1999,
        "expected_block_length_months": 12,
        "minimum_fold_pass_rate": 0.60,
        "maximum_single_regime_share": 0.50,
        "minimum_deflated_Sharpe_probability": 0.95,
        "maximum_PBO": 0.25,
        "diagnostics_cannot_rescue_failed_FWER_or_economic_gate": True,
    }, "joint inference rules differ")
    for binding in payload["bindings"].values():
        target = (repo_root / binding["path"]).resolve()
        _require(target.is_relative_to(repo_root.resolve()) and target.is_file() and not target.is_symlink(), "binding path invalid")
        _require(hashlib.sha256(target.read_bytes()).hexdigest() == binding["sha256"], "bound artifact differs")
    return {"valid": True, "trial_count": 5, "hypothesis_count": 15, "resamples": RESAMPLES, "real_outcome_access_authorized": False, "capital_authority": False}


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "joint v2 prereg exact artifact differs")
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActiveJointInferenceV2Error("joint v2 prereg must be ASCII JSON") from exc
    return validate_protocol(payload, repo_root=repo_root)


__all__ = [
    "ALPHA", "AUTHORITY", "ActiveJointInferenceV2Error", "DEFAULT_PATH", "FOLD_IDS", "HYPOTHESIS_IDS",
    "METRIC_IDS", "REGIME_IDS", "RESAMPLES", "RETURN_SEMANTICS", "TRIAL_IDS", "execute_sealed_family",
    "load_and_validate", "sealed_family_digest", "validate_protocol",
]
