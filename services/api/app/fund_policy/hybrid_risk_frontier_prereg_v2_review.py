"""Independent adversarial review gate for hybrid risk frontier preregistration v2."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-independent-review-2026-08-08.json"
REVIEW_SHA256 = "46c9295973dda3df9fb0d6ca9b9764424c7e317e1a8d865dcb57955bd0f32456"
MAX_BYTES = 2_000_000
REVIEWED_PACKAGE = {
    "preregistration": (
        "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-2026-08-08.json",
        "414f7150bc7b7ce4f6e1297c961dc546bd4b0fa7cdbb416a3f824132e744d004",
    ),
    "validator": (
        "services/api/app/fund_policy/hybrid_risk_frontier_prereg_v2.py",
        "b27be0a64888330df91bca9638166c7cfc27d142c43b6611cfce5116cf7c117b",
    ),
    "tests": (
        "services/api/tests/test_hybrid_risk_frontier_prereg_v2.py",
        "a0de67908b635f2bfdcf4f0470ba0c15d36cfc2fa8a732c6b0b66cb9ccf6f812",
    ),
}
FINDING_IDS = {
    "P1": (
        "P1_v1_owner_consideration_is_not_authoritatively_superseded",
        "P1_volatility_bands_are_uncalibrated_and_do_not_cleanly_separate_the_current_mandate",
        "P1_active_rule_and_matched_risk_evaluation_are_not_reproducibly_executable",
        "P1_optimizer_design_can_leak_prior_outcomes_and_is_materially_under_specified",
        "P1_Pareto_construction_and_owner_option_rules_are_not_deterministic",
        "P1_multiple_testing_controls_are_diagnostics_not_an_admission_rule",
    ),
    "P2": (
        "P2_paper_only_zero_weight_boundaries_are_closed_now_but_future_gates_are_unbound",
        "P2_validator_security_and_tests_do_not_exercise_semantic_fail_closed_claims",
    ),
}
AUTHORITY = {
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "outcome_access_authorized": False,
    "optimizer_execution_authorized": False,
    "policy_weights_approved": False,
    "active_overlay_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
SOURCE_AUTHORITY_FALSE = tuple(key for key in AUTHORITY if key not in {
    "owner_consideration_authorized", "owner_acceptance_authorized",
})
TIERS = ("defensive", "balanced", "growth", "aggressive", "maximum_liquid_growth")
EXPECTED_BANDS = ((0.05, 0.08), (0.08, 0.10), (0.10, 0.13), (0.13, 0.16), (0.16, 0.22))


class HybridRiskFrontierV2ReviewError(ValueError):
    """Raised when the review or its exact reviewed package differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HybridRiskFrontierV2ReviewError(message)


def _read_beneath(repo_root: Path, relative: str) -> bytes:
    path = Path(relative)
    _require(not path.is_absolute() and path.parts and ".." not in path.parts, "unsafe reviewed path")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(repo_root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in path.parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode), "reviewed path is not a regular file")
            _require(0 < info.st_size <= MAX_BYTES, "reviewed file size is outside bound")
            raw = bytearray()
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            _require(len(raw) == info.st_size and len(raw) <= MAX_BYTES, "reviewed file changed or exceeds size bound")
            return bytes(raw)
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _strict_json(raw: bytes, label: str) -> dict[str, Any]:
    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise HybridRiskFrontierV2ReviewError(f"{label} has duplicate key: {key}")
            result[key] = value
        return result

    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=object_pairs,
            parse_constant=lambda value: (_ for _ in ()).throw(
                HybridRiskFrontierV2ReviewError(f"{label} has non-finite number: {value}")
            ),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HybridRiskFrontierV2ReviewError(f"{label} must be strict ASCII JSON") from exc
    _require(isinstance(payload, dict), f"{label} must be a JSON object")
    return payload


def validate_review_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    required = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer_role", "status",
        "reviewed_package", "review_boundary", "findings", "accepted_components", "preserved_authority", "verdict",
    }
    _require(set(payload) == required, "review schema differs")
    identity = (
        payload["schema_version"], payload["artifact"], payload["as_of_date"],
        payload["owner_profile_id"], payload["status"],
    )
    _require(identity == (
        "1.0", "stage4_hybrid_risk_frontier_prereg_v2_independent_review", "2026-08-08",
        "pilot_project_owner_personal_fund", "independent_review_complete_v2_rejected_pending_remediation",
    ), "review identity differs")
    expected_package = {
        key: {"path": path, "sha256": digest}
        for key, (path, digest) in REVIEWED_PACKAGE.items()
    }
    _require(payload["reviewed_package"] == expected_package, "reviewed package declaration differs")
    findings = payload["findings"]
    _require(set(findings) == set(FINDING_IDS), "finding severities differ")
    fields = {"finding_id", "severity", "location", "finding", "impact", "required_remediation"}
    for severity, expected_ids in FINDING_IDS.items():
        entries = findings[severity]
        _require([entry.get("finding_id") for entry in entries] == list(expected_ids), f"{severity} finding ids differ")
        _require(all(set(entry) == fields and entry["severity"] == severity for entry in entries), f"{severity} finding schema differs")
    _require(payload["preserved_authority"] == AUTHORITY, "review authority differs")
    _require(payload["verdict"] == {
        "P0_findings": 0,
        "P1_findings": 6,
        "P2_findings": 2,
        "exact_package_accepted_for_owner_consideration": False,
        "owner_acceptance_granted": False,
        "outcome_or_optimizer_access_granted": False,
        "policy_or_operational_authority_granted": False,
        "acceptance_rule_applied": "owner_consideration_and_acceptance_may_be_authorized_only_when_P0_and_P1_are_zero",
    }, "review verdict differs")
    boundary = payload["review_boundary"]
    for key, value in boundary.items():
        if key not in {"scope", "owner_profile_and_v1_independent_review_inspected_only_to_verify_bound_claims"}:
            _require(value is False, f"review boundary opened: {key}")
    return dict(payload)


def _validate_preregistration(payload: Mapping[str, Any]) -> None:
    frontier = payload["strategic_risk_frontier"]
    _require(tuple(frontier) == TIERS, "risk tier order differs")
    equity_weights: list[float] = []
    for index, tier in enumerate(TIERS):
        candidate = frontier[tier]
        _require(tuple(candidate["research_volatility_band"]) == EXPECTED_BANDS[index], f"{tier} band differs")
        weights = candidate["weights"]
        _require(abs(sum(weights.values()) - 1.0) <= 1e-12, f"{tier} weights do not sum to one")
        _require(all(type(value) in {int, float} and 0.0 <= value <= 1.0 for value in weights.values()), f"{tier} weight is invalid")
        equity_weights.append(weights["global_public_equity"])
        _require(candidate["current_mandate_eligible_if_evidence_passes"] is (index < 2), f"{tier} mandate flag differs")
    _require(all(left < right for left, right in zip(equity_weights, equity_weights[1:])), "equity weights are not strictly ordered")
    preference = payload["risk_preference_policy"]
    _require(preference["current_owner_hard_volatility_ceiling"] == 0.10, "owner ceiling differs")
    _require(preference["capital_policy_above_current_ceiling_authorized"] is False, "above-ceiling policy opened")
    active = payload["active_challengers"]
    for key in ("regime_bounded_tilt_common_volatility_control", "valuation_bounded_tilt_common_volatility_control", "managed_futures"):
        _require(active[key]["capital_weight"] == 0.0 and active[key]["status"].startswith("paper_only"), f"{key} zero-weight boundary differs")
    _require(payload["matched_risk_evaluation"]["historical_pass_grants_capital_authority"] is False, "historical pass grants authority")
    _require(payload["robust_optimizer_program"]["optimizer_weights_authorized"] is False, "optimizer weights opened")
    source_authority = payload["authority"]
    _require(all(source_authority[key] is False for key in SOURCE_AUTHORITY_FALSE), "source authority opened")


def load_and_validate(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    review_relative = str(DEFAULT_PATH.relative_to(REPO_ROOT))
    review_raw = _read_beneath(repo_root, review_relative)
    _require(hashlib.sha256(review_raw).hexdigest() == REVIEW_SHA256, "independent review exact bytes differ")
    review = validate_review_payload(_strict_json(review_raw, "independent review"))
    captured: dict[str, bytes] = {}
    for key, (relative, digest) in REVIEWED_PACKAGE.items():
        captured[key] = _read_beneath(repo_root, relative)
        _require(hashlib.sha256(captured[key]).hexdigest() == digest, f"reviewed {key} bytes differ")
    preregistration = _strict_json(captured["preregistration"], "preregistration")
    _validate_preregistration(preregistration)

    owner_binding = preregistration["bindings"]["owner_profile"]
    owner_raw = _read_beneath(repo_root, owner_binding["path"])
    _require(hashlib.sha256(owner_raw).hexdigest() == owner_binding["sha256"], "bound owner profile differs")
    owner = _strict_json(owner_raw, "owner profile")
    _require(owner["mandate"]["risk_limits"]["hard_annualized_volatility_ceiling"] == 0.10, "bound owner profile ceiling differs")

    v1_review_binding = preregistration["bindings"]["superseded_v1_review"]
    v1_review_raw = _read_beneath(repo_root, v1_review_binding["path"])
    _require(hashlib.sha256(v1_review_raw).hexdigest() == v1_review_binding["sha256"], "bound v1 review differs")
    v1_review = _strict_json(v1_review_raw, "v1 independent review")
    _require(v1_review["verdict"]["exact_package_accepted_for_owner_consideration_only"] is True, "v1 consideration evidence differs")
    _require(preregistration["supersession"]["v1_owner_consideration_withdrawn"] is True, "v2 withdrawal assertion differs")

    return {
        "valid": True,
        "verdict": "rejected_pending_remediation",
        "P0_findings": 0,
        "P1_findings": 6,
        "P2_findings": 2,
        **AUTHORITY,
    }


__all__ = [
    "AUTHORITY", "DEFAULT_PATH", "FINDING_IDS", "HybridRiskFrontierV2ReviewError",
    "REPO_ROOT", "REVIEWED_PACKAGE", "REVIEW_SHA256", "load_and_validate", "validate_review_payload",
]
