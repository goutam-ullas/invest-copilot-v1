"""Exact no-results validator for the Stage 3 factor-role decision proposal."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


PROPOSAL_VERSION = "stage3-factor-role-disposition:v1"
PROPOSAL_STATUS = "owner_decision_pending_no_results_zero_authority"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PROPOSAL_PATH = "docs/fund/stage3-factor-role-disposition-proposal-2026-08-06.json"
PROPOSAL_FILE_SHA256 = "a889468ccffbf0e429efb8f3643ddad5d9ab29377e2dea5c7377a671644ff5fb"
PROPOSAL_CONTENT_HASH = "940669a05e992e7566fba46edb44b414800712487d45eeec8a11e626e84c738d"
REPO_ROOT = Path(__file__).resolve().parents[4]

REPOSITORY_BINDINGS = {
    "fiscal_methodology_v2": {
        "path": "docs/fund/stage3-fiscal-stress-method-proposal-v2-2026-08-06.json",
        "file_sha256": "ca01fc7302eaaa3154d815970ae4cd34bca3432f3ef35dce6376f7718a2500c2",
    },
    "fiscal_technology_independent_review": {
        "path": "docs/fund/stage3-fiscal-technology-foundation-independent-review-2026-08-06.json",
        "file_sha256": "bea437782264d0c5fa1fc3fffde7b06d72dab2405fa2648dc430986afa0ba7c7",
    },
    "market_liquidity_methodology_v1": {
        "path": "docs/fund/stage3-market-liquidity-method-proposal-2026-08-06.json",
        "file_sha256": "1aa1e66d73e39dd8f9d33f7e672ef74d98d61023f79a1b4dc23e20aee92c97ad",
    },
    "market_liquidity_foundation_status": {
        "path": "docs/fund/stage3-market-liquidity-source-foundation-status-2026-08-06.json",
        "file_sha256": "5821f0fdac53ba338a36276675ea51ca4b7a98224e48b1bfa605b2082c241461",
    },
    "market_liquidity_decision_memo": {
        "path": "docs/fund/stage3-market-liquidity-and-market-lineage-decision-memo-2026-08-06.md",
        "file_sha256": "827b492ecc20eb36167d3d66e363733dd79a7e0414f6146f92dcac66a982ed07",
    },
    "current_preregistration_v2": {
        "path": "docs/fund/stage3-pit-calibration-methodology-prereg-v2-2026-08-06.json",
        "file_sha256": "3a22e9c97a10a196b6afb358a0aefe84004c5b7c892d5bc4cc2504f83f85af1c",
    },
    "current_factor_binding_status_v2": {
        "path": "docs/fund/stage3-pit-factor-binding-status-v2-2026-08-06.json",
        "file_sha256": "627072e75fdc0cbe9856577889066716b9ad9343ab883e04203fad8eb889e95a",
    },
    "factor_binding_v2_independent_review": {
        "path": "docs/fund/stage3-pit-factor-binding-v2-independent-review-2026-08-06.json",
        "file_sha256": "3bb44eaabf7f1423d4f7403a0ff56633053e4a8e47368bd234fcd8fd8403f720",
    },
    "proxy_provisional_status": {
        "path": "docs/fund/stage3-proxy-provisional-acceptance-status-2026-08-06.json",
        "file_sha256": "cfc18f0f7a9db1572d1d98d9c541d2fc11578ad90666fdcde6bf11ef91dbda89",
    },
    "proxy_provisional_independent_review": {
        "path": "docs/fund/stage3-proxy-provisional-acceptance-independent-review-2026-08-06.json",
        "file_sha256": "45a868fdca2c741deb93b34943442d824e800159d52962096883cca458c5fab4",
    },
    "managed_futures_owner_acceptance": {
        "path": "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-owner-acceptance-2026-08-05.json",
        "file_sha256": "c46cf2561ea790cf46db4630e70c101968c4e5ffc2eabbed244dc88e9509e3d9",
    },
    "managed_futures_independent_review": {
        "path": "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-acceptance-independent-review-2026-08-05.json",
        "file_sha256": "37a08fcd90e74aadb4fc7cdbc5b01a58f4cdfff89921c0a4732af8bf99ca1667",
    },
    "technology_relative_operator": {
        "path": "services/api/app/fund_policy/pit_calibration_methodology.py",
        "file_sha256": "d435fc5ae5f4eec01b1259578bd6dce34c0cd4417d2e12e9d0ebaff5c16cd2be",
    },
}

AUTHORITY = {
    "historical_pit_authorized": False,
    "scenario_outcomes_authorized": False,
    "calibration_authorized": False,
    "factor_admission_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
OWNER_OPTIONS = [
    {
        "option_id": "accept_role_reclassification",
        "decision": "accept_role_reclassification_for_successor_binding_and_no_results_prereg_v3",
    },
    {
        "option_id": "retain_all_factor_joint_vector",
        "decision": "retain_current_all_factor_joint_vector_and_accept_no_calibration",
    },
]
EXPECTED_TOP_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "proposal_version",
    "status",
    "purpose",
    "repository_bindings",
    "current_contract_preservation",
    "availability_findings",
    "recommended_two_track_architecture",
    "role_dispositions",
    "prohibited_uses_under_current_contracts",
    "alternatives_rejected",
    "owner_decision_required",
    "no_results_controls",
    "authority",
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    ).hexdigest()


def _reject_non_finite(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite proposal metadata is prohibited")
    if isinstance(value, Mapping):
        for nested in value.values():
            _reject_non_finite(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_non_finite(nested)


def validate_repository_bindings() -> None:
    for name, binding in REPOSITORY_BINDINGS.items():
        path = REPO_ROOT / binding["path"]
        if not path.is_file():
            raise ValueError(f"factor-role repository binding is missing: {name}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != binding["file_sha256"]:
            raise ValueError(f"factor-role repository binding changed: {name}")


def validate_factor_role_disposition(
    payload: Mapping[str, Any], *, verify_repository_artifacts: bool = True
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise TypeError("factor-role proposal must be a mapping")
    _reject_non_finite(payload)
    if set(payload) != EXPECTED_TOP_KEYS:
        raise ValueError("factor-role proposal fields differ from the exact contract")
    if canonical_hash(payload) != PROPOSAL_CONTENT_HASH:
        raise ValueError("factor-role proposal differs from the exact frozen content hash")
    if payload.get("schema_version") != "1.0" or payload.get("proposal_version") != PROPOSAL_VERSION:
        raise ValueError("factor-role proposal version mismatch")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID or payload.get("status") != PROPOSAL_STATUS:
        raise ValueError("factor-role proposal owner or pending status mismatch")
    if payload.get("repository_bindings") != REPOSITORY_BINDINGS:
        raise ValueError("factor-role proposal repository bindings are not exact")
    if verify_repository_artifacts:
        validate_repository_bindings()

    preservation = payload["current_contract_preservation"]
    if preservation != {
        "existing_factor_binding_modified": False,
        "existing_preregistration_modified": False,
        "existing_status_modified": False,
        "current_factor_count": 11,
        "current_admissible_factor_count": 0,
        "current_blocked_factor_count": 11,
        "current_calibration_input_emitted": False,
        "proposal_is_successor_design_input_only": True,
    }:
        raise ValueError("current binding, preregistration, or status preservation changed")

    findings = payload["availability_findings"]
    if (
        findings["fiscal_stress_v2"]["first_episode_eligibility_no_earlier_than_approximately"]
        != "2035-11"
        or findings["market_liquidity_v1"]["usable_prebreak_two_leg_composite_exists"] is not False
        or findings["market_liquidity_v1"]["first_episode_eligibility_no_earlier_than_approximately"]
        != "2045-12"
        or findings["technology_relative_equity"] != {
            "two_leg_arithmetic_implemented": True,
            "market_input_lineage_resolved": False,
            "current_calibration_eligible": False,
        }
        or findings["provisional_proxies"]["count"] != 8
        or findings["provisional_proxies"]["final_reassessment_mandatory"] is not True
        or findings["managed_futures"] != {
            "status": "paper_only",
            "deployable_weight": 0,
            "candidate_admission_granted": False,
        }
    ):
        raise ValueError("factor availability findings changed")

    tracks = payload["recommended_two_track_architecture"]
    if tracks["subject_to_explicit_owner_acceptance"] is not True:
        raise ValueError("two-track architecture must remain subject to owner acceptance")
    core = tracks["track_1_deployable_core_calibration"]
    if core["principle"] != (
        "deployable_core_calibration_must_not_be_blocked_by_structurally_unavailable_factors"
    ) or any(
        core[field] is not False
        for field in (
            "fiscal_stress_in_historical_joint_vector",
            "market_liquidity_in_historical_joint_vector",
            "scenario_magnitudes_produced_by_this_proposal",
            "weights_produced_by_this_proposal",
            "factor_admissions_produced_by_this_proposal",
            "capital_deployment_authorized_by_this_proposal",
        )
    ):
        raise ValueError("deployable-core successor boundary changed")
    monitor = tracks["track_2_forward_regime_monitoring"]
    if any(
        monitor[field] is not False
        for field in (
            "historical_joint_calibration_permitted",
            "scenario_magnitude_input_permitted",
            "weight_input_permitted",
            "factor_admission_input_permitted",
            "risk_flag_use_currently_permitted",
            "silent_risk_flag_promotion_permitted",
        )
    ):
        raise ValueError("forward-monitor authority boundary changed")

    decision = payload["owner_decision_required"]
    if (
        decision["decision_status"] != "pending"
        or decision["options"] != OWNER_OPTIONS
        or decision["selected_option_id"] is not None
        or decision["owner_acceptance_recorded"] is not False
        or decision["selection_by_inference_permitted"] is not False
    ):
        raise ValueError("owner decision must remain exact and pending")
    if payload["authority"] != AUTHORITY or any(payload["authority"].values()):
        raise ValueError("factor-role proposal authority must remain exactly false")
    controls = payload["no_results_controls"]
    if any(value is not False for value in controls.values()):
        raise ValueError("factor-role proposal must remain no-results and non-mutating")

    return {
        "valid": True,
        "proposal_version": PROPOSAL_VERSION,
        "owner_profile_id": OWNER_PROFILE_ID,
        "content_hash": PROPOSAL_CONTENT_HASH,
        "status": PROPOSAL_STATUS,
        "owner_decision_pending": True,
        "existing_contracts_modified": False,
        "calibration_authorized": False,
        "factor_admission_authorized": False,
        "capital_deployment_authorized": False,
    }
