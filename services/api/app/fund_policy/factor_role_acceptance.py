"""Fail-closed validation for the Stage 3 factor-role owner acceptance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-factor-role-disposition-owner-acceptance-2026-08-06.json"
PROPOSAL_PATH = "docs/fund/stage3-factor-role-disposition-proposal-2026-08-06.json"
PROPOSAL_FILE_SHA256 = "a889468ccffbf0e429efb8f3643ddad5d9ab29377e2dea5c7377a671644ff5fb"
PROPOSAL_CANONICAL_SHA256 = "940669a05e992e7566fba46edb44b414800712487d45eeec8a11e626e84c738d"
REVIEW_PATH = "docs/fund/stage3-factor-role-disposition-independent-review-2026-08-06.json"
REVIEW_FILE_SHA256 = "9fde8c8c38bbcc7095e3cc8ae806ad60014afc4f858b76cf5f4ff4904bf2ad07"
REVIEW_CANONICAL_SHA256 = "a1b68d5909ed8683554a98b6a1cdeb3e4c8c00407b39bf96b7cb0f0a252d1a34"
ACCEPTANCE_CANONICAL_SHA256 = "2b0b7f58a71c8c49ba53e8d8c4a5fce48a5695b2b5ec90da3bcc3fea4f00d8d7"


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _exact(value: Any, fields: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise ValueError(f"{label} fields differ from the exact acceptance contract")
    return value


def validate_factor_role_acceptance(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    record = _exact(payload, {
        "schema_version", "artifact", "owner_profile_id", "decision", "accepted_at",
        "accepted_timezone", "owner_decision_source", "accepted_proposal",
        "accepted_proposal_review", "accepted_decision_scope", "preserved_gates", "authority",
    }, "acceptance")
    expected = {
        "schema_version": "1.0",
        "artifact": "stage3_factor_role_disposition_owner_acceptance",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "decision": "accept_role_reclassification_for_successor_binding_and_no_results_prereg_v3",
        "accepted_at": "2026-08-06T20:25:06+02:00",
        "accepted_timezone": "Europe/Amsterdam",
    }
    if any(record[key] != value for key, value in expected.items()):
        raise ValueError("acceptance identity or decision differs")
    source = _exact(record["owner_decision_source"], {
        "channel", "verbatim_response", "authentication_level", "cryptographic_signature_present",
    }, "owner source")
    if source != {
        "channel": "codex_task_owner_response",
        "verbatim_response": "1. Yes accepted",
        "authentication_level": "procedural_owner_attestation_not_cryptographically_signed",
        "cryptographic_signature_present": False,
    }:
        raise ValueError("owner acceptance source differs")
    proposal = _exact(record["accepted_proposal"], {
        "reference", "file_sha256", "canonical_content_sha256",
    }, "accepted proposal")
    if proposal != {
        "reference": PROPOSAL_PATH,
        "file_sha256": PROPOSAL_FILE_SHA256,
        "canonical_content_sha256": PROPOSAL_CANONICAL_SHA256,
    }:
        raise ValueError("accepted proposal binding differs")
    review = _exact(record["accepted_proposal_review"], {
        "reference", "file_sha256", "canonical_content_sha256", "disposition",
    }, "accepted proposal review")
    if review != {
        "reference": REVIEW_PATH,
        "file_sha256": REVIEW_FILE_SHA256,
        "canonical_content_sha256": REVIEW_CANONICAL_SHA256,
        "disposition": "clean_for_explicit_owner_decision_only",
    }:
        raise ValueError("accepted review binding differs")
    for binding, file_hash, content_hash in (
        (proposal, PROPOSAL_FILE_SHA256, PROPOSAL_CANONICAL_SHA256),
        (review, REVIEW_FILE_SHA256, REVIEW_CANONICAL_SHA256),
    ):
        path = repo_root / str(binding["reference"])
        if not path.is_file() or _sha256(path) != file_hash:
            raise ValueError("accepted evidence is missing or hash-mismatched")
        if canonical_hash(json.loads(path.read_text(encoding="utf-8"))) != content_hash:
            raise ValueError("accepted evidence canonical content differs")
    scope = _exact(record["accepted_decision_scope"], {
        "two_track_successor_architecture", "successor_factor_binding_development",
        "results_blind_preregistration_v3_development", "fiscal_stress_v2_historical_joint_vector",
        "market_liquidity_v1_historical_joint_vector", "fiscal_stress_v2_current_role",
        "market_liquidity_v1_current_role", "current_risk_flag_authority",
    }, "accepted scope")
    if not all(scope[key] is True for key in (
        "two_track_successor_architecture", "successor_factor_binding_development",
        "results_blind_preregistration_v3_development",
    )) or any(scope[key] is not False for key in (
        "fiscal_stress_v2_historical_joint_vector", "market_liquidity_v1_historical_joint_vector",
        "current_risk_flag_authority",
    )):
        raise ValueError("accepted scope overstates or understates the selected option")
    gates = _exact(record["preserved_gates"], {
        "exact_successor_factor_binding_required", "results_blind_preregistration_v3_required",
        "point_in_time_lineage_required_for_every_core_factor", "historical_market_outcome_lineage_required",
        "sample_and_episode_gates_required", "eight_proxy_final_reassessment_required",
        "independent_review_required", "future_factor_admission_requires_explicit_owner_acceptance",
        "managed_futures_remains_paper_only_zero_weight",
    }, "preserved gates")
    if any(value is not True for value in gates.values()):
        raise ValueError("a required successor gate was weakened")
    authority = _exact(record["authority"], {
        "successor_design_authorized", "historical_outcome_inspection_authorized",
        "calibration_run_authorized", "factor_admission_authorized", "scenario_magnitude_authorized",
        "portfolio_weight_authorized", "capital_deployment_authorized", "orders_authorized",
        "trades_authorized",
    }, "authority")
    if authority["successor_design_authorized"] is not True or any(
        authority[key] is not False for key in authority if key != "successor_design_authorized"
    ):
        raise ValueError("acceptance authority exceeds successor design")
    content_hash = canonical_hash(record)
    if content_hash != ACCEPTANCE_CANONICAL_SHA256:
        raise ValueError("acceptance canonical content differs")
    return {
        "valid": True,
        "content_hash": content_hash,
        "selected_option": "accept_role_reclassification",
        "successor_design_authorized": True,
        "calibration_run_authorized": False,
        "capital_deployment_authorized": False,
    }


def load_and_validate_factor_role_acceptance(path: Path = DEFAULT_ACCEPTANCE_PATH) -> dict[str, Any]:
    return validate_factor_role_acceptance(json.loads(path.read_text(encoding="utf-8")))
