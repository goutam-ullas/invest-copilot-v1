"""Synthetic-diagnostic-only successor to active joint inference v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import active_evidence_consumption_v2 as evidence
from app.fund_policy import active_joint_inference_v2 as legacy_joint


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-active-joint-inference-prereg-v3-2026-08-08.json"
ARTIFACT_SHA256 = "ed8a27bf24c07c9f70853ed3dd745c3c58c5a286c735e24df000d391a6cfe3cc"
EVIDENCE_PROTOCOL_SHA256 = "8c9762796e66a9f984536469848cf56a92031013618644eaf25e90d53c9f85ab"
LEGACY_JOINT_PROTOCOL_SHA256 = "2fd2322b71b94b0e9b99e74a540498018f40868e95a800ed3c53d7af5cb109d3"
LEGACY_JOINT_IMPLEMENTATION_SHA256 = "cf67f3584e43660b9dd176bc7886adfcb7cdcc936ba465db3479a8131fb06f19"
PROTOCOL_BINDINGS = {
    "active_evidence_consumption_v2": {
        "path": "docs/fund/stage4-active-evidence-consumption-prereg-v2-2026-08-08.json",
        "sha256": EVIDENCE_PROTOCOL_SHA256,
    },
    "legacy_joint_v2_protocol": {
        "path": "docs/fund/stage4-active-joint-inference-prereg-v2-2026-08-08.json",
        "sha256": LEGACY_JOINT_PROTOCOL_SHA256,
    },
    "legacy_joint_v2_implementation": {
        "path": "services/api/app/fund_policy/active_joint_inference_v2.py",
        "sha256": LEGACY_JOINT_IMPLEMENTATION_SHA256,
    },
}
TRIAL_IDS = legacy_joint.TRIAL_IDS
AUTHORITY = {
    "synthetic_diagnostic_execution_authorized": True,
    "real_outcomes_present": False,
    "real_outcome_access_authorized": False,
    "real_prior_access_authorized": False,
    "real_evidence_consumption_authorized": False,
    "real_joint_inference_authorized": False,
    "admission_evidence_authorized": False,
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


class ActiveJointInferenceV3Error(ValueError):
    """Raised when joint v3 receives anything beyond its frozen authority."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ActiveJointInferenceV3Error(message)


def _assert_bindings() -> None:
    _require(evidence.ARTIFACT_SHA256 == EVIDENCE_PROTOCOL_SHA256, "evidence protocol identity differs")
    _require(hashlib.sha256(evidence.DEFAULT_PATH.read_bytes()).hexdigest() == EVIDENCE_PROTOCOL_SHA256, "evidence protocol bytes differ")
    _require(hashlib.sha256(legacy_joint.DEFAULT_PATH.read_bytes()).hexdigest() == LEGACY_JOINT_PROTOCOL_SHA256, "legacy joint protocol differs")
    _require(hashlib.sha256(Path(legacy_joint.__file__).read_bytes()).hexdigest() == LEGACY_JOINT_IMPLEMENTATION_SHA256, "legacy joint implementation differs")


def execute_synthetic_diagnostics(value: evidence.SyntheticDiagnosticFamily) -> Mapping[str, Any]:
    """Execute frozen statistics while permanently denying evidentiary meaning."""
    _assert_bindings()
    try:
        artifacts = evidence.validate_synthetic_diagnostics(value)
        legacy = dict(legacy_joint.execute_sealed_family(artifacts))
    except (evidence.ActiveEvidenceConsumptionV2Error, legacy_joint.ActiveJointInferenceV2Error) as exc:
        raise ActiveJointInferenceV3Error(f"synthetic diagnostics rejected: {exc}") from exc

    trial_diagnostics = []
    for row in legacy.get("trial_results", ()):
        diagnostic = {key: item for key, item in row.items() if key not in {"status", "capital_authority_granted"}}
        diagnostic.update({
            "synthetic_diagnostic_signal": row.get("status") == "shadow_candidate_only",
            "evidence_class": evidence.EVIDENCE_CLASS,
            "admission_evidence_eligible": False,
            "capital_authority_granted": False,
        })
        trial_diagnostics.append(diagnostic)

    return {
        "status": "synthetic_diagnostic_complete_no_admission_authority",
        "kernel_diagnostic_status": legacy.get("status"),
        "evidence_class": evidence.EVIDENCE_CLASS,
        "synthetic_diagnostic_only": True,
        "real_evidence": False,
        "admission_evidence_eligible": False,
        "legacy_self_hashes_are_admission_evidence": False,
        "synthetic_diagnostic_sha256": value.diagnostic_sha256,
        "familywise_alpha": legacy.get("familywise_alpha"),
        "resamples": legacy.get("resamples"),
        "hypothesis_ids": legacy.get("hypothesis_ids"),
        "validity_diagnostics": legacy.get("validity", []),
        "trial_diagnostics": trial_diagnostics,
        "synthetic_signal_trial_ids": tuple(
            row["trial_id"] for row in trial_diagnostics if row["synthetic_diagnostic_signal"]
        ),
        "authority": dict(AUTHORITY),
        "real_joint_inference_authorized": False,
        "capital_authority_granted": False,
    }


def execute_real_joint_inference() -> None:
    """Fail closed until all exact post-outcome artifacts have trusted hashes."""
    try:
        evidence.consume_real_evidence()
    except evidence.ActiveEvidenceConsumptionV2Error as exc:
        raise ActiveJointInferenceV3Error(f"real joint inference unavailable: {exc}") from exc
    raise ActiveJointInferenceV3Error("real joint inference requires a reviewed implementation successor")


def validate_protocol(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose", "bindings",
        "admissible_current_input", "synthetic_output_contract", "future_real_joint_gate", "preserved_joint_rules",
        "failure_semantics", "authority",
    }
    _require(set(payload) == expected, "joint v3 protocol schema differs")
    _require(
        (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"])
        == ("3.0", "stage4_active_joint_inference_prereg_v3", "2026-08-08", "pilot_project_owner_personal_fund"),
        "joint v3 protocol identity differs",
    )
    current = payload["admissible_current_input"]
    _require(current["only_exact_type"] == "active_evidence_consumption_v2.SyntheticDiagnosticFamily", "joint v3 input type differs")
    _require(current["arbitrary_arrays_or_caller_authored_evidence_accepted"] is False, "arbitrary inputs opened")
    output = payload["synthetic_output_contract"]
    _require(output["evidence_class"] == evidence.EVIDENCE_CLASS, "joint v3 evidence class differs")
    _require(output["admission_evidence_eligible"] is False and output["capital_authority_granted"] is False, "joint v3 output authority opened")
    gate = payload["future_real_joint_gate"]
    _require(gate["exact_configured_paths"] == evidence.FUTURE_REAL_EVIDENCE_PATHS, "real joint paths differ")
    _require(gate["trusted_sha256"] == evidence.TRUSTED_FUTURE_SHA256, "real joint trusted hashes differ")
    _require(gate["current_state"] == "uncallable", "real joint gate opened")
    for key in (
        "canonical_raw_input_required", "deterministic_recomputation_required", "exact_content_hashes_required",
        "independent_review_zero_P0_and_zero_P1_required",
        "post_outcome_execution_manifest_binding_all_three_required",
    ):
        _require(gate[key] is True, f"real joint requirement disabled: {key}")
    _require(gate["caller_authored_reviews_manifests_paths_hashes_or_arrays_accepted"] is False, "caller evidence opened")
    _require(payload["authority"] == AUTHORITY, "joint v3 authority differs")
    _require(payload["bindings"] == PROTOCOL_BINDINGS, "joint v3 binding metadata differs")
    for binding in PROTOCOL_BINDINGS.values():
        raw = evidence._read_beneath(repo_root, binding["path"])
        _require(hashlib.sha256(raw).hexdigest() == binding["sha256"], "joint v3 binding differs")
    return {
        "valid": True,
        "synthetic_diagnostics_only": True,
        "real_joint_inference_callable": False,
        "real_outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "capital_authority": False,
    }


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    expected_path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    _require(path.resolve() == expected_path.resolve(), "only exact configured joint v3 path accepted")
    raw = evidence._read_beneath(repo_root, DEFAULT_PATH.relative_to(REPO_ROOT).as_posix())
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "joint v3 prereg exact bytes differ")
    return validate_protocol(evidence._strict_json(raw), repo_root=repo_root)


__all__ = [
    "ARTIFACT_SHA256", "AUTHORITY", "DEFAULT_PATH", "TRIAL_IDS", "ActiveJointInferenceV3Error",
    "execute_real_joint_inference", "execute_synthetic_diagnostics", "load_and_validate", "validate_protocol",
]
