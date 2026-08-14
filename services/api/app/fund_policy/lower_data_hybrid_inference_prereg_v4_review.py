"""Public-only validator for the independent V4 preregistration review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = (
    REPO_ROOT
    / "docs/fund/stage4-lower-data-hybrid-inference-prereg-v4-independent-review-2026-08-08.json"
)
REVIEW_ARTIFACT_SHA256 = "32406266e80a67fefdf192bba3eb33cecfe71ec4bcb6ed695756cf541c1db04a"
REVIEWED_FILES = {
    "preregistration": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v4-2026-08-08.json",
        "a9d8b443ff4424ea0f8a76bc3e14f8e32f98d6876c211d5e1e27054ecf222553",
    ),
    "validator": (
        "services/api/app/fund_policy/lower_data_hybrid_inference_prereg_v4.py",
        "90dd2ac88a34151333c9b5495ea9e2f80cda920f9fe66cbfa0cf156f7ed25237",
    ),
    "tests": (
        "services/api/tests/test_lower_data_hybrid_inference_prereg_v4.py",
        "a8f0b1d39255d683d11eb808c4da4fcdd3c19dd7f49a8b8caffd38774bcee9f8",
    ),
}
BOUND_V3_REJECTION = (
    "docs/fund/stage4-lower-data-hybrid-inference-prereg-v3-independent-review-2026-08-08.json",
    "18b913edac874a82e1305dbd79b00c29507272e180eb6a929b8b1c2a789a6311",
)
EXPECTED_DEPENDENCIES = {
    "v3_method": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v3-2026-08-08.json",
        "cf1690c54e434cc8cf3d78e69fcb2da84962ba000c5d0affefbc77307532dd68",
    ),
    "v3_rejection": BOUND_V3_REJECTION,
    "reviewed_evidence_gate": (
        "docs/fund/stage4-reviewed-real-evidence-gate-v1-2026-08-08.json",
        "bd948d058e6e48dd8a73c42c7ff42efe29e7f5f31a95afb2dff7f5dad7b4fc54",
    ),
}
EXPECTED_TRANSITIVE_DEPENDENCIES = {
    "v2_method": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-2026-08-08.json",
        "f73a6d3aa6fd1f7dee840b8574a2762623d1e71135d585d19ef6bf550708dc41",
    ),
    "v2_rejection": (
        "docs/fund/stage4-lower-data-hybrid-inference-prereg-v2-independent-review-2026-08-08.json",
        "0505e22cad105d06ddcbdeffa87e6f509e42267c56508b7f2a93c4b506bc1f0a",
    ),
    "optimizer_v2_method_source": (
        "docs/fund/stage4-robust-frontier-optimizer-prereg-v2-2026-08-08.json",
        "4cd4ee8cb13ccc6739182ecd3d046e6dc639bfdd732897625b47e5c7daef1666",
    ),
    "static_frontier": (
        "docs/fund/stage4-static-risk-budget-frontier-prereg-v1-2026-08-08.json",
        "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
    ),
}
V3_P1_FINDING_IDS = {
    "P1_static_exact_anchor_rebalance_conflicts_with_bound_turnover_ceiling",
    "P1_active_diagnostic_scope_opens_without_a_reviewed_executable_contract",
}
EXPECTED_FINDINGS = {
    "P2_runtime_golden_fixtures_remain_required_for_decimal_and_failure_edges": "P2",
    "P2_static_turnover_reporting_and_legacy_annual_label_need_runtime_clarity": "P2",
    "P2_immediate_trade_cost_annualization_is_frozen_but_economically_conservative": "P2",
    "P2_prior_and_bootstrap_edge_behavior_remains_for_runtime_closure": "P2",
    "P2_missing_real_stress_hurdle_and_simultaneous_intervals_still_block_decisions": "P2",
    "P2_lower_data_and_proxy_limits_constrain_decade_generalization": "P2",
}
ALLOWED_TRUE_AUTHORITY = {
    "independent_review_complete",
    "results_blind_static_runtime_construction_authorized",
    "results_blind_optimizer_runtime_construction_authorized",
    "results_blind_combined_ten_candidate_runtime_construction_authorized",
}


class LowerDataHybridInferencePreregV4ReviewError(ValueError):
    """Raised when the public V4 review or one of its exact bindings differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LowerDataHybridInferencePreregV4ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LowerDataHybridInferencePreregV4ReviewError(
                    f"duplicate JSON key: {key}"
                )
            result[key] = value
        return result

    def reject_constant(token: str) -> None:
        raise LowerDataHybridInferencePreregV4ReviewError(
            f"non-finite JSON constant: {token}"
        )

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LowerDataHybridInferencePreregV4ReviewError(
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
    _require(
        candidate.is_file() and not candidate.is_symlink(),
        f"binding missing or unsafe: {relative}",
    )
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
    """Verify exact public files without importing reviewed runtime modules."""
    _verify_registry(REVIEWED_FILES, repo_root=repo_root)
    _verify_registry(EXPECTED_DEPENDENCIES, repo_root=repo_root)
    _verify_registry(EXPECTED_TRANSITIVE_DEPENDENCIES, repo_root=repo_root)


def validate_review(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    """Validate the V4 review without importing V4 or touching private evidence."""
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH.relative_to(REPO_ROOT)
    canonical_raw = canonical_path.read_bytes()
    _require(
        hashlib.sha256(canonical_raw).hexdigest() == REVIEW_ARTIFACT_SHA256,
        "canonical V4 review hash differs",
    )
    canonical = _strict_json(canonical_raw)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")

    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_lower_data_hybrid_inference_prereg_v4_independent_review",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer_role": "independent_codex_reviewer",
        "status": "independent_review_complete_v4_accepted_for_results_blind_ten_candidate_runtime_construction_only",
    }
    _require(
        all(payload.get(key) == value for key, value in identity.items()),
        "V4 review identity differs",
    )
    _require(
        payload.get("reviewed_files") == _registry_payload(REVIEWED_FILES),
        "reviewed file registry differs",
    )
    _require(
        payload.get("bound_v3_rejection")
        == {"path": BOUND_V3_REJECTION[0], "sha256": BOUND_V3_REJECTION[1]},
        "bound V3 rejection differs",
    )
    _require(
        payload.get("verified_public_dependency_bindings")
        == _registry_payload(EXPECTED_DEPENDENCIES),
        "public dependency registry differs",
    )
    _require(
        payload.get("verified_transitive_public_bindings")
        == _registry_payload(EXPECTED_TRANSITIVE_DEPENDENCIES),
        "transitive public dependency registry differs",
    )

    boundary = payload.get("review_boundary")
    _require(
        isinstance(boundary, Mapping)
        and boundary
        and all(value is False for value in boundary.values()),
        "results-blind review boundary opened",
    )
    strengths = payload.get("verified_strengths")
    _require(
        isinstance(strengths, Mapping)
        and strengths
        and all(value is True for value in strengths.values()),
        "verified strength registry differs",
    )

    assessments = payload.get("v3_P1_remediation_assessment")
    _require(
        isinstance(assessments, list) and len(assessments) == 2,
        "V3 P1 assessment count differs",
    )
    assessed_ids = {
        item.get("v3_finding_id")
        for item in assessments
        if isinstance(item, Mapping)
    }
    _require(assessed_ids == V3_P1_FINDING_IDS, "V3 P1 assessment identities differ")
    _require(
        all(str(item.get("disposition", "")).startswith("closed") for item in assessments),
        "a V3 P1 remediation is not closed",
    )

    findings = payload.get("findings")
    _require(isinstance(findings, list) and len(findings) == 6, "finding count differs")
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
        payload.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 6},
        "severity counts differ",
    )

    verdict = payload.get("verdict")
    _require(isinstance(verdict, Mapping), "verdict missing")
    required_true = {
        "both_v3_P1_findings_closed",
        "chronology_182_60_122_accepted",
        "strictly_prior_information_barrier_accepted",
        "ten_candidate_mathematical_contract_accepted_for_construction",
        "static_runtime_construction_may_proceed_results_blind",
        "optimizer_runtime_construction_may_proceed_results_blind",
        "combined_ten_candidate_runtime_construction_may_proceed_results_blind",
    }
    required_false = {
        "active_runtime_construction_or_execution_may_proceed",
        "private_evidence_consumption_may_proceed",
        "runtime_execution_or_inference_may_proceed",
        "candidate_evaluation_comparison_or_selection_may_proceed",
        "Pareto_or_owner_options_may_proceed",
        "policy_allocation_capital_order_or_trade_authority_granted",
    }
    _require(
        all(verdict.get(key) is True for key in required_true),
        "accepted construction verdict field differs",
    )
    _require(
        all(verdict.get(key) is False for key in required_false),
        "private execution or decision verdict field opened",
    )
    _require(
        (
            verdict.get("P0_findings"),
            verdict.get("P1_findings"),
            verdict.get("P2_findings"),
        )
        == (0, 0, 6),
        "verdict severity counts differ",
    )

    authority = payload.get("authority")
    _require(isinstance(authority, Mapping), "authority missing")
    _require(set(authority) >= ALLOWED_TRUE_AUTHORITY, "authority registry incomplete")
    _require(
        all(value is (key in ALLOWED_TRUE_AUTHORITY) for key, value in authority.items()),
        "private execution or investment authority opened",
    )

    if verify_bound_files:
        verify_public_bindings(repo_root=repo_root)
        prereg_path = _resolve_public_file(repo_root, REVIEWED_FILES["preregistration"][0])
        preregistration = _strict_json(prereg_path.read_bytes())
        _require(
            preregistration.get("bindings") == _registry_payload(EXPECTED_DEPENDENCIES),
            "V4 internal binding registry differs",
        )
        gate = preregistration.get("static_turnover_gate")
        _require(isinstance(gate, Mapping), "V4 static turnover gate missing")
        _require(gate.get("ceiling") == 0.25, "V4 static turnover ceiling differs")
        _require(
            gate.get("above_ceiling")
            == "do_not_trade_record_turnover_breach_and_mark_entire_static_candidate_path_ineligible",
            "V4 static turnover failure disposition differs",
        )
        _require(
            gate.get("partial_rebalance_staged_transition_constraint_waiver_or_delayed_retry")
            is False,
            "V4 static turnover fallback opened",
        )
        active = preregistration.get("active_scope")
        _require(
            isinstance(active, Mapping)
            and active.get("active_candidates_executed_by_v4") == 0
            and active.get("active_returns_signals_state_risk_matching_or_costs_computed")
            is False,
            "V4 active runtime opened",
        )
    return dict(payload)


def load_and_validate_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Load the canonical public review and return its fail-closed disposition."""
    path = repo_root / REVIEW_PATH.relative_to(REPO_ROOT)
    payload = _strict_json(path.read_bytes())
    validate_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "accepted_for_results_blind_ten_candidate_runtime_construction_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 6,
        "both_v3_P1_findings_closed": True,
        "ten_candidate_runtime_construction_may_proceed_results_blind": True,
        "private_evidence_consumption_authorized": False,
        "runtime_execution_or_inference_authorized": False,
        "candidate_selection_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "ALLOWED_TRUE_AUTHORITY",
    "BOUND_V3_REJECTION",
    "EXPECTED_DEPENDENCIES",
    "EXPECTED_FINDINGS",
    "EXPECTED_TRANSITIVE_DEPENDENCIES",
    "LowerDataHybridInferencePreregV4ReviewError",
    "REPO_ROOT",
    "REVIEWED_FILES",
    "REVIEW_ARTIFACT_SHA256",
    "REVIEW_PATH",
    "V3_P1_FINDING_IDS",
    "load_and_validate_review",
    "validate_review",
    "verify_public_bindings",
]
