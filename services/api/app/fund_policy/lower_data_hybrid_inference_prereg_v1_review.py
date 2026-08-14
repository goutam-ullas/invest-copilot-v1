"""Validate the public-only independent review of lower-data hybrid prereg v1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v1-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "82ce8cfd9a9f1a54d671679085cc7e3ecd63d87bb5602dad9150eebba815eba5"
EXPECTED_REVIEWED_FILES = {
    "preregistration": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v1-2026-08-08.json",
        "b1a8ab67ce5dd60c3bff4d8182edcea1fb0c971995f9e3a56bdf7cc81860eb4a",
    ),
    "validator": (
        "services/api/app/fund_policy/lower_data_hybrid_inference_prereg_v1.py",
        "a6233b7c68a186ea4dcfb450fde63a4e643b1cb66c2afea4b93f85d04e32e87c",
    ),
    "tests": (
        "services/api/tests/test_lower_data_hybrid_inference_prereg_v1.py",
        "ccd35eb34f7e768fecdf074997de7682044c479bf6547584d16c30eb8d59979e",
    ),
}
EXPECTED_DEPENDENCIES = {
    "reviewed_evidence_gate": (
        "docs/fund/stage4-reviewed-real-evidence-gate-v1-2026-08-08.json",
        "bd948d058e6e48dd8a73c42c7ff42efe29e7f5f31a95afb2dff7f5dad7b4fc54",
    ),
    "reviewed_evidence_gate_validator": (
        "services/api/app/fund_policy/reviewed_real_evidence_gate_v1.py",
        "8473820366cb8772aed2f32d9406aeaa40b4758a216a6e957072d37a6b96e902",
    ),
    "reviewed_evidence_gate_tests": (
        "services/api/tests/test_reviewed_real_evidence_gate_v1.py",
        "5c2bf551452f9ff209e56afc7a4029e83f90d4c237ae7a3be7481d0235f1528a",
    ),
    "static_frontier": (
        "docs/fund/stage4-static-risk-budget-frontier-prereg-v1-2026-08-08.json",
        "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
    ),
    "optimizer_v2": (
        "docs/fund/stage4-robust-frontier-optimizer-prereg-v2-2026-08-08.json",
        "4cd4ee8cb13ccc6739182ecd3d046e6dc639bfdd732897625b47e5c7daef1666",
    ),
    "active_executor_v2": (
        "docs/fund/stage4-active-overlay-executor-prereg-v2-2026-08-08.json",
        "99d5fb9ce3a45340067a1977869568e52d82851e3603b8d2ef9cbd254b36d273",
    ),
    "joint_inference_v3": (
        "docs/fund/stage4-active-joint-inference-prereg-v3-2026-08-08.json",
        "ed8a27bf24c07c9f70853ed3dd745c3c58c5a286c735e24df000d391a6cfe3cc",
    ),
    "Pareto_v3": (
        "docs/fund/stage4-pareto-owner-options-prereg-v3-2026-08-08.json",
        "7cfe67e72c5cdc09d17e60d2179e01b89c82204d7be2acf69b6bf04e83ddc6b5",
    ),
}
EXPECTED_FINDINGS = {
    "P1_results_blind_validator_crosses_the_private_replay_boundary": "P1",
    "P1_static_chronology_state_and_rebalance_priority_are_not_closed": "P1",
    "P1_forward_prior_estimator_and_numerics_are_not_reproducibly_complete": "P1",
    "P1_optimizer_turnover_state_is_incompatible_with_the_bound_v2_contract": "P1",
    "P1_active_real_input_timing_burn_in_and_matched_risk_path_are_not_executable": "P1",
    "P1_common_cost_and_tax_accounting_is_conflicting_and_can_double_count_product_fees": "P1",
    "P1_stationary_bootstrap_estimand_and_adaptive_path_treatment_are_not_frozen": "P1",
    "P1_active_multiplicity_and_economic_admission_conflict_with_bound_joint_v3": "P1",
    "P1_common_window_metrics_and_real_Pareto_contract_do_not_close": "P1",
    "P2_lower_data_single_window_limits_regime_and_decade_generalization": "P2",
    "P2_FX_and_product_proxy_scope_is_not_carried_into_candidate_labels": "P2",
    "P2_static_required_measurements_are_not_all_in_the_lower_data_output_registry": "P2",
}


class LowerDataHybridInferencePreregV1ReviewError(ValueError):
    """Raised when the canonical review or one of its public bindings differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LowerDataHybridInferencePreregV1ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items):
        value: dict[str, Any] = {}
        for key, item in items:
            if key in value:
                raise LowerDataHybridInferencePreregV1ReviewError(
                    f"duplicate JSON key: {key}"
                )
            value[key] = item
        return value

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=pairs,
            parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise LowerDataHybridInferencePreregV1ReviewError(
            "review is not strict ASCII JSON"
        ) from exc
    _require(isinstance(payload, dict), "review must be a JSON object")
    return payload


def _resolve_public_file(repo_root: Path, relative: str) -> Path:
    root = repo_root.resolve()
    candidate = root / relative
    _require(
        candidate.is_file() and not candidate.is_symlink(),
        f"binding missing or unsafe: {relative}",
    )
    target = candidate.resolve()
    _require(target.is_relative_to(root), f"binding escapes repository: {relative}")
    _require("/.fund-account-truth/" not in f"/{relative}", "private binding is forbidden")
    return target


def _validate_bindings(
    actual: Any,
    expected: Mapping[str, tuple[str, str]],
    *,
    repo_root: Path,
) -> None:
    _require(isinstance(actual, Mapping), "binding registry must be an object")
    _require(set(actual) == set(expected), "binding registry differs")
    for binding_id, (relative, digest) in expected.items():
        _require(
            actual[binding_id] == {"path": relative, "sha256": digest},
            f"binding declaration differs: {binding_id}",
        )
        _require(
            _sha256(_resolve_public_file(repo_root, relative)) == digest,
            f"bound public bytes drifted: {binding_id}",
        )


def validate_lower_data_hybrid_inference_prereg_v1_review(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    """Validate the rejection without importing any reviewed runtime or private gate."""
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    canonical_raw = canonical_path.read_bytes()
    _require(_sha256(canonical_path) == CANONICAL_SHA256, "canonical review hash differs")
    canonical = _strict_json(canonical_raw)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")

    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_lower_data_hybrid_inference_prereg_v1_independent_review",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer_role": "independent_codex_reviewer",
        "status": "independent_review_complete_v1_rejected_pending_results_blind_remediation",
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")

    findings = payload.get("findings")
    _require(isinstance(findings, list) and len(findings) == 12, "finding registry differs")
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
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 9, "P2": 3}, "severity counts differ")

    strengths = payload.get("verified_strengths")
    _require(isinstance(strengths, Mapping) and all(value is True for value in strengths.values()), "verified strengths differ")
    boundary = payload.get("review_boundary")
    _require(isinstance(boundary, Mapping) and all(value is False for value in boundary.values()), "review boundary opened")

    verdict = payload.get("verdict")
    _require(verdict.get("P0_findings") == 0, "P0 verdict differs")
    _require(verdict.get("P1_findings") == 9, "P1 verdict differs")
    _require(verdict.get("P2_findings") == 3, "P2 verdict differs")
    _require(verdict.get("chronology_182_60_122_accepted") is True, "chronology disposition differs")
    _require(verdict.get("lookahead_barrier_accepted_at_principle_level") is True, "lookahead disposition differs")
    _require(verdict.get("above_10_percent_research_options_handling_accepted") is True, "risk-option disposition differs")
    for key in (
        "method_preregistration_accepted",
        "runtime_construction_may_proceed",
        "private_evidence_consumption_may_proceed",
        "inference_or_candidate_evaluation_may_proceed",
        "policy_allocation_capital_order_or_trade_authority_granted",
    ):
        _require(verdict.get(key) is False, f"rejection gate opened: {key}")

    authority = payload.get("authority")
    _require(authority.get("independent_review_complete") is True, "review completion differs")
    _require(authority.get("results_blind_remediation_design_authorized") is True, "remediation authority differs")
    _require(
        all(
            value is False
            for key, value in authority.items()
            if key not in {"independent_review_complete", "results_blind_remediation_design_authorized"}
        ),
        "runtime or capital authority opened",
    )

    if verify_bound_files:
        _validate_bindings(payload.get("reviewed_files"), EXPECTED_REVIEWED_FILES, repo_root=repo_root)
        _validate_bindings(
            payload.get("verified_public_dependency_bindings"),
            EXPECTED_DEPENDENCIES,
            repo_root=repo_root,
        )
        prereg = _strict_json(
            _resolve_public_file(repo_root, EXPECTED_REVIEWED_FILES["preregistration"][0]).read_bytes()
        )
        _require(prereg.get("bindings") == payload.get("verified_public_dependency_bindings"), "preregistration internal bindings differ")

    return dict(payload)


def load_and_validate_lower_data_hybrid_inference_prereg_v1_review(
    *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    """Load the canonical public-only review and return its fail-closed disposition."""
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    payload = _strict_json(path.read_bytes())
    validate_lower_data_hybrid_inference_prereg_v1_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "rejected_pending_results_blind_v2_remediation",
        "P0_findings": 0,
        "P1_findings": 9,
        "P2_findings": 3,
        "chronology_182_60_122_accepted": True,
        "above_10_percent_research_options_handling_accepted": True,
        "runtime_construction_may_proceed": False,
        "private_evidence_consumption_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256",
    "DEFAULT_PATH",
    "EXPECTED_DEPENDENCIES",
    "EXPECTED_FINDINGS",
    "EXPECTED_REVIEWED_FILES",
    "LowerDataHybridInferencePreregV1ReviewError",
    "REPO_ROOT",
    "load_and_validate_lower_data_hybrid_inference_prereg_v1_review",
    "validate_lower_data_hybrid_inference_prereg_v1_review",
]
