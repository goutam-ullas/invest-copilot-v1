"""Public-only validator for the independent V3 preregistration review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v3-independent-review-2026-08-08.json"
)
REVIEW_ARTIFACT_SHA256 = "18b913edac874a82e1305dbd79b00c29507272e180eb6a929b8b1c2a789a6311"
REVIEWED_FILES = {
    "preregistration": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v3-2026-08-08.json",
        "cf1690c54e434cc8cf3d78e69fcb2da84962ba000c5d0affefbc77307532dd68",
    ),
    "validator": (
        "services/api/app/fund_policy/lower_data_hybrid_inference_prereg_v3.py",
        "4798d4d685800fbf81c2cd4c311976bdb677281674b42cdce8e0c68707bbae7a",
    ),
    "tests": (
        "services/api/tests/test_lower_data_hybrid_inference_prereg_v3.py",
        "0bc6b115cd543c63dd2a833f54b8c00f55767e167d18a6ff9a4cc045761c7c14",
    ),
}
BOUND_V2_REJECTION = (
    "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-independent-review-2026-08-08.json",
    "0505e22cad105d06ddcbdeffa87e6f509e42267c56508b7f2a93c4b506bc1f0a",
)
EXPECTED_DEPENDENCIES = {
    "v2_method": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-2026-08-08.json",
        "f73a6d3aa6fd1f7dee840b8574a2762623d1e71135d585d19ef6bf550708dc41",
    ),
    "v2_rejection": BOUND_V2_REJECTION,
    "reviewed_evidence_gate": (
        "docs/fund/stage4-reviewed-real-evidence-gate-v1-2026-08-08.json",
        "bd948d058e6e48dd8a73c42c7ff42efe29e7f5f31a95afb2dff7f5dad7b4fc54",
    ),
    "optimizer_v2_method_source": (
        "docs/fund/stage4-robust-frontier-optimizer-prereg-v2-2026-08-08.json",
        "4cd4ee8cb13ccc6739182ecd3d046e6dc639bfdd732897625b47e5c7daef1666",
    ),
}
V2_P1_FINDING_IDS = {
    "P1_projected_grid_state_can_bypass_actual_turnover_hard_constraint",
    "P1_optimizer_objective_still_double_counts_embedded_product_fees",
    "P1_common_monthly_net_return_and_state_ledger_is_not_numerically_closed",
}
EXPECTED_FINDINGS = {
    "P1_static_exact_anchor_rebalance_conflicts_with_bound_turnover_ceiling": "P1",
    "P1_active_diagnostic_scope_opens_without_a_reviewed_executable_contract": "P1",
    "P2_optimizer_candidate_set_inheritance_and_decimal_edges_need_runtime_fixtures": "P2",
    "P2_immediate_trade_cost_annualization_is_frozen_but_economically_conservative": "P2",
    "P2_prior_and_bootstrap_edge_behavior_remains_for_runtime_closure": "P2",
    "P2_missing_real_stress_hurdle_and_simultaneous_intervals_still_block_Pareto": "P2",
    "P2_lower_data_and_proxy_limits_constrain_decade_generalization": "P2",
}
ALLOWED_TRUE_AUTHORITY = {
    "independent_review_complete",
    "results_blind_v4_remediation_design_authorized",
    "optimizer_runtime_construction_authorized",
}


class LowerDataHybridInferencePreregV3ReviewError(ValueError):
    """Raised when the public review or one of its exact bindings differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LowerDataHybridInferencePreregV3ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LowerDataHybridInferencePreregV3ReviewError(
                    f"duplicate JSON key: {key}"
                )
            result[key] = value
        return result

    def reject_constant(token: str) -> None:
        raise LowerDataHybridInferencePreregV3ReviewError(
            f"non-finite JSON constant: {token}"
        )

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LowerDataHybridInferencePreregV3ReviewError(
            "review is not strict ASCII JSON"
        ) from exc
    _require(isinstance(payload, dict), "review must be a JSON object")
    return payload


def _resolve_public_file(repo_root: Path, relative: str) -> Path:
    relative_path = Path(relative)
    _require(not relative_path.is_absolute(), f"absolute binding is forbidden: {relative}")
    _require(".." not in relative_path.parts, f"parent traversal is forbidden: {relative}")
    _require(".fund-account-truth" not in relative_path.parts, "private binding is forbidden")
    _require(".env" not in relative_path.parts, "environment binding is forbidden")
    root = repo_root.resolve()
    candidate = root / relative_path
    _require(candidate.is_file() and not candidate.is_symlink(), f"binding missing or unsafe: {relative}")
    target = candidate.resolve()
    _require(target.is_relative_to(root), f"binding escapes repository: {relative}")
    return target


def _registry_payload(
    registry: Mapping[str, tuple[str, str]],
) -> dict[str, dict[str, str]]:
    return {
        key: {"path": path, "sha256": digest}
        for key, (path, digest) in registry.items()
    }


def _verify_registry(
    registry: Mapping[str, tuple[str, str]], *, repo_root: Path
) -> None:
    for binding_id, (relative, expected_sha256) in registry.items():
        actual = _sha256(_resolve_public_file(repo_root, relative))
        _require(actual == expected_sha256, f"bound public bytes drifted: {binding_id}")


def verify_public_bindings(*, repo_root: Path = REPO_ROOT) -> None:
    """Verify only the exact public files reviewed by this artifact."""
    _verify_registry(REVIEWED_FILES, repo_root=repo_root)
    _verify_registry(EXPECTED_DEPENDENCIES, repo_root=repo_root)


def validate_review(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    """Validate the V3 rejection without importing V3 or touching private evidence."""
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH.relative_to(REPO_ROOT)
    canonical_raw = canonical_path.read_bytes()
    _require(
        hashlib.sha256(canonical_raw).hexdigest() == REVIEW_ARTIFACT_SHA256,
        "canonical V3 review hash differs",
    )
    canonical = _strict_json(canonical_raw)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")

    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_lower_data_hybrid_inference_prereg_v3_independent_review",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer_role": "independent_codex_reviewer",
        "status": "independent_review_complete_v3_rejected_pending_results_blind_v4_remediation",
    }
    _require(
        all(payload.get(key) == value for key, value in identity.items()),
        "V3 review identity differs",
    )
    _require(
        payload.get("reviewed_files") == _registry_payload(REVIEWED_FILES),
        "reviewed file registry differs",
    )
    _require(
        payload.get("bound_v2_rejection")
        == {"path": BOUND_V2_REJECTION[0], "sha256": BOUND_V2_REJECTION[1]},
        "bound V2 rejection differs",
    )
    _require(
        payload.get("verified_public_dependency_bindings")
        == _registry_payload(EXPECTED_DEPENDENCIES),
        "public dependency registry differs",
    )

    boundary = payload.get("review_boundary")
    _require(
        isinstance(boundary, Mapping) and boundary and all(value is False for value in boundary.values()),
        "results-blind review boundary opened",
    )
    strengths = payload.get("verified_strengths")
    _require(
        isinstance(strengths, Mapping) and strengths and all(value is True for value in strengths.values()),
        "verified strength registry differs",
    )

    assessments = payload.get("v2_P1_remediation_assessment")
    _require(isinstance(assessments, list) and len(assessments) == 3, "V2 P1 assessment count differs")
    assessed_ids = {
        item.get("v2_finding_id")
        for item in assessments
        if isinstance(item, Mapping)
    }
    _require(assessed_ids == V2_P1_FINDING_IDS, "V2 P1 assessment identities differ")
    _require(
        all(str(item.get("disposition", "")).startswith("closed") for item in assessments),
        "a V2 P1 remediation is not closed",
    )

    findings = payload.get("findings")
    _require(isinstance(findings, list) and len(findings) == 7, "finding count differs")
    actual_findings = {
        item.get("finding_id"): item.get("severity")
        for item in findings
        if isinstance(item, Mapping)
    }
    _require(actual_findings == EXPECTED_FINDINGS, "finding identities or severities differ")
    _require(
        all(item.get("detail") and item.get("required_remediation") for item in findings),
        "finding detail or remediation missing",
    )
    _require(
        payload.get("severity_counts") == {"P0": 0, "P1": 2, "P2": 5},
        "severity counts differ",
    )

    verdict = payload.get("verdict")
    _require(isinstance(verdict, Mapping), "verdict missing")
    required_true = {
        "all_three_v2_P1_findings_closed",
        "chronology_182_60_122_accepted",
        "strictly_prior_information_barrier_accepted",
        "optimizer_mathematical_contract_accepted_for_construction",
        "blocked_Pareto_disposition_accepted",
        "optimizer_runtime_construction_may_proceed",
    }
    required_false = {
        "static_mathematical_contract_accepted_for_construction",
        "active_execution_or_admission_accepted",
        "static_runtime_construction_may_proceed",
        "combined_static_optimizer_runtime_construction_may_proceed",
        "private_evidence_consumption_may_proceed",
        "runtime_execution_or_inference_may_proceed",
        "candidate_evaluation_or_selection_may_proceed",
        "policy_allocation_capital_order_or_trade_authority_granted",
    }
    _require(all(verdict.get(key) is True for key in required_true), "accepted verdict field differs")
    _require(all(verdict.get(key) is False for key in required_false), "closed verdict field opened")
    _require(
        (verdict.get("P0_findings"), verdict.get("P1_findings"), verdict.get("P2_findings"))
        == (0, 2, 5),
        "verdict severity counts differ",
    )

    authority = payload.get("authority")
    _require(isinstance(authority, Mapping), "authority missing")
    _require(set(authority) >= ALLOWED_TRUE_AUTHORITY, "authority registry incomplete")
    _require(
        all(
            value is (key in ALLOWED_TRUE_AUTHORITY)
            for key, value in authority.items()
        ),
        "runtime execution or investment authority opened",
    )

    if verify_bound_files:
        verify_public_bindings(repo_root=repo_root)
        prereg_path = _resolve_public_file(repo_root, REVIEWED_FILES["preregistration"][0])
        preregistration = _strict_json(prereg_path.read_bytes())
        _require(
            preregistration.get("bindings") == _registry_payload(EXPECTED_DEPENDENCIES),
            "V3 internal binding registry differs",
        )
    return dict(payload)


def load_and_validate_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Load the canonical public review and return its fail-closed disposition."""
    path = repo_root / REVIEW_PATH.relative_to(REPO_ROOT)
    payload = _strict_json(path.read_bytes())
    validate_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "rejected_pending_results_blind_v4_remediation",
        "P0_findings": 0,
        "P1_findings": 2,
        "P2_findings": 5,
        "all_three_v2_P1_findings_closed": True,
        "optimizer_runtime_construction_may_proceed": True,
        "static_runtime_construction_may_proceed": False,
        "combined_static_optimizer_runtime_construction_may_proceed": False,
        "private_evidence_consumption_authorized": False,
        "runtime_execution_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "ALLOWED_TRUE_AUTHORITY",
    "BOUND_V2_REJECTION",
    "EXPECTED_DEPENDENCIES",
    "EXPECTED_FINDINGS",
    "LowerDataHybridInferencePreregV3ReviewError",
    "REPO_ROOT",
    "REVIEWED_FILES",
    "REVIEW_ARTIFACT_SHA256",
    "REVIEW_PATH",
    "V2_P1_FINDING_IDS",
    "load_and_validate_review",
    "validate_review",
    "verify_public_bindings",
]
