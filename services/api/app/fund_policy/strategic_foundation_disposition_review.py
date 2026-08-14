"""Strict validator for the strategic foundation disposition independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = Path(
    "docs/fund/stage4-strategic-foundation-disposition-independent-review-2026-08-08.json"
)
CANONICAL_REVIEW_SHA256 = "cb2633b1d9e92dd80af93cd1fc3db91d79b73fddadcb5fbbd6e42be603ff26c4"
EXPECTED_BINDINGS = {
    "disposition": (
        "docs/fund/stage4-strategic-foundation-disposition-2026-08-08.json",
        "b56e7e7f523e37c4deba07350c1a07b25cacfeb8dc5a23fadd7f56f3cb24061d",
        "reviewed_exact_bytes",
    ),
    "validator": (
        "services/api/app/fund_policy/strategic_foundation_disposition.py",
        "a14c9236c395b3c0220ec15dab0fd9466b2e0d68f80b3d2bd2297cea4f4823a8",
        "reviewed_exact_bytes",
    ),
    "tests": (
        "services/api/tests/test_strategic_foundation_disposition.py",
        "b3385a91c9164bf2a55ac8158f0fdc4ae115b04cc0c97c83f78fdf845ce61626",
        "reviewed_exact_bytes",
    ),
    "v10_accepted_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json",
        "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6",
        "exact_predecessor_review",
    ),
    "v11_accepted_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json",
        "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694",
        "exact_predecessor_review",
    ),
    "power_v1_rejected_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json",
        "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500",
        "exact_predecessor_review",
    ),
    "power_v2_rejected_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json",
        "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655",
        "exact_predecessor_review",
    ),
    "power_v3_rejected_review": (
        "docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json",
        "86dbb2581a245a37241940b7741b04f04bfe197b36c5889c47c2e9bd56ee77df",
        "exact_predecessor_review",
    ),
}


class StrategicFoundationDispositionReviewError(ValueError):
    """Raised when the review or any exact binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicFoundationDispositionReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _load(path: Path) -> dict[str, Any]:
    _require(path.is_file() and not path.is_symlink(), f"unsafe or missing JSON: {path}")
    try:
        payload = json.loads(
            path.read_text(encoding="ascii"), object_pairs_hook=_strict_object
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicFoundationDispositionReviewError(
            "review is not strict ASCII JSON"
        ) from exc
    _require(isinstance(payload, dict), "review must be an object")
    return payload


def validate_strategic_foundation_disposition_review(
    payload: Mapping[str, Any],
    *,
    repo_root: Path = REPO_ROOT,
    require_canonical: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH
    _require(
        canonical_path.is_file() and not canonical_path.is_symlink(),
        "canonical review missing or unsafe",
    )
    _require(
        _sha256(canonical_path) == CANONICAL_REVIEW_SHA256,
        "canonical review hash differs",
    )
    canonical = _load(canonical_path)
    if require_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")

    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_foundation_disposition_independent_review",
        "review_version": "strategic-foundation-disposition-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_exact_package_rejected_baseline_preregistration_development_closed",
        "additive_review_only": True,
        "reviewed_package_edited": False,
    }
    _require(
        all(payload.get(key) == value for key, value in identity.items()),
        "review identity differs",
    )

    bindings = payload.get("bindings")
    _require(
        isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS),
        "binding registry differs",
    )
    if verify_bound_files:
        for key, (relative, digest, role) in EXPECTED_BINDINGS.items():
            _require(
                bindings[key]
                == {"path": relative, "sha256": digest, "role": role},
                f"binding differs: {key}",
            )
            target = repo_root / relative
            _require(
                target.is_file()
                and not target.is_symlink()
                and _sha256(target) == digest,
                f"bound bytes differ: {key}",
            )

    expected_findings = [
        "F01_exact_disposition_identity_and_bytes_are_not_enforced",
        "F02_accepted_foundation_reviews_are_not_exactly_bound",
        "F03_rejected_power_chain_is_not_exactly_bound",
        "F04_governance_baseline_definition_is_semantically_rebindable",
        "F05_zero_authority_is_not_closed_as_an_exact_schema",
        "F06_payload_controlled_reference_paths_escape_the_governed_repository_boundary",
    ]
    findings = payload.get("findings")
    _require(
        isinstance(findings, Mapping) and list(findings) == expected_findings,
        "finding registry differs",
    )
    _require(
        all(item.get("severity") == "P1" for item in findings.values()),
        "finding severities differ",
    )
    _require(
        payload.get("severity_counts") == {"P0": 0, "P1": 6, "P2": 0, "P3": 0},
        "severity counts differ",
    )

    predecessor = payload.get("confirmed_predecessor_semantics", {})
    _require(
        predecessor
        == {
            "v10": {
                "accepted_as": "synthetic_executor_foundation_only",
                "ready_for_inference_power_or_calibration": False,
                "operational_or_capital_authority_granted": False,
            },
            "v11": {
                "accepted_as": "N148_lower_data_synthetic_research_executor_only",
                "replacement_for_v10": False,
                "five_fold_equivalence": False,
                "ready_for_power_empirical_use_inference_or_admission": False,
                "empirical_or_operational_authority_granted": False,
            },
            "power_v1_v2_v3": {
                "each_exact_package_accepted": False,
                "each_capacity_pilot_authorized": False,
                "each_synthetic_or_full_power_execution_authorized": False,
                "each_empirical_inference_or_admission_authorized": False,
                "each_allocation_order_or_trading_authority_granted": False,
            },
        },
        "predecessor semantics differ",
    )

    verdict = payload.get("verdict", {})
    expected_false = {
        "exact_package_accepted",
        "baseline_preregistration_development_authorized",
        "accepted_v10_v11_foundations_changed",
        "rejected_power_v1_v2_v3_chain_changed",
        "power_or_capacity_execution_authorized",
        "outcome_access_or_empirical_tournament_authorized",
        "shadow_tournament_may_change_governance_baseline",
        "baseline_weights_authorized",
        "allocation_or_capital_deployment_authorized",
        "orders_or_trades_authorized",
    }
    _require(
        set(verdict) == expected_false | {"acceptance_rule_applied"},
        "verdict key set differs",
    )
    _require(
        all(verdict[key] is False for key in expected_false),
        "review opens authority",
    )
    _require(
        verdict.get("acceptance_rule_applied")
        == "P1_findings_reject_exact_package_and_keep_baseline_preregistration_development_closed",
        "acceptance rule differs",
    )

    boundary = payload.get("review_boundary", {})
    _require(
        boundary
        == {
            "reviewed_package_files_edited": False,
            "outcomes_prices_NAV_FX_account_or_database_values_accessed": False,
            "power_capacity_or_synthetic_tournament_execution_run": False,
            "weights_allocations_orders_or_trades_created_or_authorized": False,
            "focused_results_blind_review_tests_only": True,
        },
        "review boundary differs",
    )
    return dict(payload)


def load_and_validate_strategic_foundation_disposition_review(
    *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    payload = _load(repo_root / REVIEW_PATH)
    validate_strategic_foundation_disposition_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "rejected",
        "P0_findings": 0,
        "P1_findings": 6,
        "baseline_preregistration_development_authorized": False,
        "power_or_capacity_authorized": False,
        "empirical_authority": False,
        "weights_or_deployment_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_REVIEW_SHA256",
    "EXPECTED_BINDINGS",
    "REPO_ROOT",
    "REVIEW_PATH",
    "StrategicFoundationDispositionReviewError",
    "load_and_validate_strategic_foundation_disposition_review",
    "validate_strategic_foundation_disposition_review",
]
