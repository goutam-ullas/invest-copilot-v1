"""Independent adversarial review gate for the hybrid v3 foundation."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v3-independent-review-2026-08-08.json"
MANIFEST_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v3-2026-08-08.json"
ARTIFACT_SHA256 = "7885cf4fb328fdc8eea7998f98de002bda0209be43bb9340aaaf199eba204d16"
MAX_BYTES = 2_000_000
P1_IDS = (
    "P1_cross_package_candidate_identity_and_return_lineage_are_not_closed",
    "P1_active_timing_and_real_input_boundary_are_not_fail_closed",
    "P1_optimizer_tie_break_and_dependency_environment_are_not_fully_frozen",
    "P1_Pareto_construction_has_no_frozen_candidate_universe_or_foundation_identity",
    "P1_manifest_optimizer_authority_conflicts_with_bound_subpackage",
)
P2_IDS = (
    "P2_separate_future_gates_are_named_but_not_exactly_bound",
    "P2_strict_parsing_and_path_security_are_inconsistent_across_the_bound_package",
)
PRESERVED_AUTHORITY = {
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "outcome_access_authorized": False,
    "real_prior_access_authorized": False,
    "optimizer_execution_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
ACTIVE_ARTIFACT_SHA256 = "4273a8962e956dcb023543d1a48ef464eff81252cb91a41c67f03ad637432cea"
ACTIVE_RULE_ID = "long_cash_trend_two_month_hysteresis_common_lagged_ewma"
REFERENCE_RULE_ID = "same_anchor_static_monthly_rebalanced_matched_lagged_ewma"


class HybridFoundationReviewError(ValueError):
    """Raised when the review record or its exact evidence fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridFoundationReviewError(message)


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    _require(
        bool(parts)
        and not Path(relative).is_absolute()
        and all(part not in {"", ".", ".."} for part in parts),
        "unsafe review evidence path",
    )
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        descriptor = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            _require(
                stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_BYTES,
                "review evidence must be a bounded regular file",
            )
            chunks: list[bytes] = []
            size = 0
            while size <= MAX_BYTES:
                chunk = os.read(descriptor, min(65_536, MAX_BYTES + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
            raw = b"".join(chunks)
            _require(len(raw) == info.st_size and len(raw) <= MAX_BYTES, "review evidence changed or exceeds size bound")
            return raw
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> dict[str, Any]:
    _require(0 < len(raw) <= MAX_BYTES, "review JSON exceeds byte boundary")

    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _require(key not in result, f"duplicate review JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise HybridFoundationReviewError(f"non-finite review JSON number: {value}")

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=object_pairs,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HybridFoundationReviewError("review must be strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "review JSON object required")
    return payload


def derive_rule_identity(rule_id: str) -> str:
    return hashlib.sha256(f"{ACTIVE_ARTIFACT_SHA256}|{rule_id}".encode("ascii")).hexdigest()


def validate_review_semantics(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> None:
    expected_top = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer_role", "status",
        "findings", "reviewed_foundation", "bound_packages", "review_boundary",
        "required_P1_remediation_disposition", "accepted_components", "preserved_authority", "verdict",
    }
    _require(set(payload) == expected_top, "review schema differs")
    identity = (
        payload["schema_version"], payload["artifact"], payload["as_of_date"],
        payload["owner_profile_id"], payload["status"],
    )
    _require(identity == (
        "1.0", "stage4_hybrid_foundation_manifest_v3_independent_review", "2026-08-08",
        "pilot_project_owner_personal_fund", "independent_review_complete_v3_rejected_pending_remediation",
    ), "review identity differs")

    findings = payload["findings"]
    _require(set(findings) == {"P0", "P1", "P2"} and findings["P0"] == [], "review P0 ledger differs")
    _require(tuple(row["finding_id"] for row in findings["P1"]) == P1_IDS, "review P1 ledger differs")
    _require(tuple(row["finding_id"] for row in findings["P2"]) == P2_IDS, "review P2 ledger differs")
    _require(all(row["severity"] == "P1" for row in findings["P1"]), "review P1 severity differs")
    _require(all(row["severity"] == "P2" for row in findings["P2"]), "review P2 severity differs")

    boundary = payload["review_boundary"]
    for key in (
        "reviewed_files_edited", "outcome_values_accessed", "real_prior_values_accessed",
        "optimizer_executed", "backtest_or_calibration_run", "policy_weights_or_active_overlays_applied",
        "instrument_allocation_deployment_order_or_trade_action_run",
    ):
        _require(boundary[key] is False, f"review boundary opened: {key}")

    _require(payload["preserved_authority"] == PRESERVED_AUTHORITY, "review authority differs")
    verdict = payload["verdict"]
    _require((verdict["P0_findings"], verdict["P1_findings"], verdict["P2_findings"]) == (0, 5, 2), "review finding counts differ")
    for key in (
        "all_six_v2_P1_remediations_closed", "exact_foundation_accepted_for_owner_consideration",
        "owner_acceptance_granted", "outcome_or_prior_access_granted", "optimizer_execution_granted",
        "policy_or_operational_authority_granted",
    ):
        _require(verdict[key] is False, f"review verdict escalated: {key}")

    dispositions = payload["required_P1_remediation_disposition"]
    _require(tuple(dispositions) == (
        "authoritative_v1_supersession",
        "no_uncalibrated_volatility_or_10_percent_ambiguity",
        "exact_executable_active_timing_hysteresis_cost_and_matched_risk",
        "optimizer_fully_frozen_before_outcomes_with_dependency_failure_closed",
        "deterministic_Pareto_construction",
        "corrected_joint_multiplicity_and_economic_admission",
    ), "six-P1 disposition ledger differs")
    _require(dispositions["authoritative_v1_supersession"] == "closed", "v1 supersession disposition differs")
    _require(dispositions["no_uncalibrated_volatility_or_10_percent_ambiguity"] == "closed", "volatility disposition differs")
    _require(all(value.startswith("not_closed") for value in tuple(dispositions.values())[2:]), "open P1 dispositions were closed")

    reviewed = payload["reviewed_foundation"]
    _require(set(reviewed) == {"manifest", "validator", "tests", "required_remediation_checklist"}, "reviewed foundation ledger differs")
    for binding in reviewed.values():
        _require(set(binding) == {"path", "sha256"}, "reviewed foundation binding schema differs")
        raw = _read_beneath(repo_root, binding["path"])
        _require(hashlib.sha256(raw).hexdigest() == binding["sha256"], "reviewed foundation evidence differs")

    manifest_binding = reviewed["manifest"]
    manifest = _strict_json(_read_beneath(repo_root, manifest_binding["path"]))
    _require(payload["bound_packages"] == manifest["packages"], "review package ledger differs from manifest")
    _require(len(payload["bound_packages"]) == 18, "review must bind all 18 package files")
    for binding in payload["bound_packages"].values():
        _require(set(binding) == {"path", "sha256"}, "bound package schema differs")
        raw = _read_beneath(repo_root, binding["path"])
        _require(hashlib.sha256(raw).hexdigest() == binding["sha256"], "bound package evidence differs")

    _require(manifest["authority"]["optimizer_execution_authorized"] is False, "manifest optimizer authority opened")
    optimizer = _strict_json(_read_beneath(repo_root, manifest["packages"]["optimizer_artifact"]["path"]))
    _require(optimizer["authority"]["synthetic_optimizer_execution_authorized_when_dependencies_present"] is True, "recorded optimizer authority conflict disappeared")
    pareto = _strict_json(_read_beneath(repo_root, manifest["packages"]["pareto_artifact"]["path"]))
    _require("owner_profile_id" not in pareto, "recorded Pareto identity mismatch disappeared")

    joint = _strict_json(_read_beneath(repo_root, manifest["packages"]["joint_inference_artifact"]["path"]))
    shadow = joint["prospective_shadow_gate"]
    _require(shadow["challenger_rule_identity_sha256"] == derive_rule_identity(ACTIVE_RULE_ID), "active rule identity hash differs")
    _require(shadow["reference_rule_identity_sha256"] == derive_rule_identity(REFERENCE_RULE_ID), "reference rule identity hash differs")


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "review exact artifact differs")
    payload = _strict_json(raw)
    validate_review_semantics(payload, repo_root=repo_root)
    return {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 5,
        "P2_findings": 2,
        "owner_consideration_authorized": False,
        "outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "optimizer_execution_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = DEFAULT_PATH.relative_to(REPO_ROOT)
    return validate_raw(_read_beneath(repo_root, str(relative)), repo_root=repo_root)


__all__ = [
    "ARTIFACT_SHA256", "DEFAULT_PATH", "HybridFoundationReviewError", "P1_IDS", "P2_IDS",
    "PRESERVED_AUTHORITY", "derive_rule_identity", "load_and_validate", "validate_raw",
    "validate_review_semantics",
]
