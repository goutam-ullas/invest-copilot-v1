"""Synthetic-only Pareto diagnostics and a closed real-evidence gate, v3."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PROTOCOL = "stage4_pareto_owner_options_prereg_v3"
SYNTHETIC_FIXTURE_ID = "pareto_v3_exact_15_candidate_diagnostic_fixture_2026_08_08"

FOUNDATION_BINDINGS = {
    "owner_profile": {
        "path": "services/api/config/fund_owners/pilot_project_owner_personal_fund.json",
        "sha256": "d96d94f8caba41a6682293db56750d8f5aaf7f4b91c92f9f1963faa70bf6df78",
    },
    "rejected_v4_review": {
        "path": "docs/fund/stage4-hybrid-foundation-manifest-v4-independent-review-2026-08-08.json",
        "sha256": "b08d9917859e1edab2e60edb072a10aec483e9d940b968ae7f0ecf57bac987cc",
    },
    "pareto_v2_artifact": {
        "path": "docs/fund/stage4-pareto-owner-options-prereg-v2-2026-08-08.json",
        "sha256": "99fe0e4df5135214237e73b2ab4841afb15b8d1758a8bf4151c20c9de4b708c2",
    },
    "pareto_v2_builder": {
        "path": "services/api/app/fund_policy/pareto_owner_options_v2.py",
        "sha256": "58c597d88b338ddec3fdc53e505d8e676e540c737fb69153db13bf0d40c75ca7",
    },
    "pareto_v2_tests": {
        "path": "services/api/tests/test_pareto_owner_options_v2.py",
        "sha256": "3279604af383ca3e9a00ec473a95ec7e7f59ad89b259281e97b71687435a4a09",
    },
}

ANCHOR_IDS = (
    "F1_defensive_25_equity",
    "F2_balanced_45_equity",
    "F3_growth_65_equity",
    "F4_aggressive_80_equity",
    "F5_maximum_liquid_growth_100_equity",
)
CANDIDATE_KINDS = ("static_anchor", "robust_optimizer", "trend_active")
CANDIDATE_LEDGER = tuple(
    {
        "candidate_id": (
            anchor_id if kind == "static_anchor" else f"{kind}__{anchor_id}"
        ),
        "candidate_kind": kind,
        "anchor_id": anchor_id,
    }
    for kind in CANDIDATE_KINDS
    for anchor_id in ANCHOR_IDS
)

METRIC_ORDER = (
    "after_cost_after_tax_real_return_range",
    "volatility",
    "maximum_drawdown",
    "expected_shortfall",
    "recovery_time",
    "failure_probability",
    "tax",
    "cost",
    "turnover",
    "model_uncertainty",
)
METRIC_RULES = {
    "after_cost_after_tax_real_return_range": ("maximize", "lower", 0.000001, 0.0001),
    "volatility": ("minimize", "upper", 0.000001, 0.0001),
    "maximum_drawdown": ("minimize", "upper", 0.000001, 0.0001),
    "expected_shortfall": ("minimize", "upper", 0.000001, 0.0001),
    "recovery_time": ("minimize", "upper", 0.000001, 0.01),
    "failure_probability": ("minimize", "upper", 0.000001, 0.0001),
    "tax": ("minimize", "upper", 0.000001, 0.0001),
    "cost": ("minimize", "upper", 0.000001, 0.0001),
    "turnover": ("minimize", "upper", 0.000001, 0.0001),
    "model_uncertainty": ("minimize", "upper", 0.000001, 0.0001),
}
CURRENT_TARGET = 0.08
CURRENT_CEILING = 0.10
CEILING_TOLERANCE = 0.000001
ROLE_ORDER = ("lowest_risk", "closest_current_target", "highest_supported_risk")
WITHIN_CEILING = "within_current_10_percent_ceiling"
AMENDMENT_REQUIRED = "mandate_amendment_required_above_10_percent_ceiling"

# These locations must be set in source after the named artifacts exist and have
# independent reviews. They are intentionally not function arguments.
REAL_EVIDENCE_BINDINGS: Mapping[str, Mapping[str, str | None]] = {
    "canonical_static_metrics": {
        "path": None,
        "sha256": None,
        "review_path": None,
        "review_sha256": None,
    },
    "optimizer_results": {
        "path": None,
        "sha256": None,
        "review_path": None,
        "review_sha256": None,
    },
    "active_joint_disposition": {
        "path": None,
        "sha256": None,
        "review_path": None,
        "review_sha256": None,
    },
    "post_outcome_evidence_manifest": {
        "path": None,
        "sha256": None,
        "review_path": None,
        "review_sha256": None,
    },
}
REAL_OWNER_OPTION_BUILD_ENABLED = False

AUTHORITY = {
    "owner_evidence_authorized": False,
    "owner_consideration_authorized": False,
    "owner_acceptance_authorized": False,
    "recommendation_authorized": False,
    "winner_selection_authorized": False,
    "policy_weights_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def validate_foundation_bindings(*, repo_root: Path = REPO_ROOT) -> None:
    """Require exact owner, rejected-review, and predecessor bytes."""

    for name, binding in FOUNDATION_BINDINGS.items():
        try:
            raw = (repo_root / binding["path"]).read_bytes()
        except OSError as exc:
            raise ValueError(f"{name} binding is unavailable") from exc
        if hashlib.sha256(raw).hexdigest() != binding["sha256"]:
            raise ValueError(f"{name} binding differs")


def _interval(lower: float, upper: float) -> dict[str, float]:
    return {"lower": lower, "upper": upper}


def _exact_synthetic_fixture() -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for index, identity in enumerate(CANDIDATE_LEDGER):
        anchor_index = index % len(ANCHOR_IDS)
        kind_index = index // len(ANCHOR_IDS)
        volatility_upper = 0.055 + 0.012 * anchor_index + 0.002 * kind_index
        metrics = {
            "after_cost_after_tax_real_return_range": _interval(
                0.018 + 0.007 * anchor_index - 0.001 * kind_index,
                0.038 + 0.008 * anchor_index - 0.001 * kind_index,
            ),
            "volatility": _interval(volatility_upper - 0.008, volatility_upper),
            "maximum_drawdown": _interval(0.07 + 0.025 * anchor_index, 0.11 + 0.03 * anchor_index),
            "expected_shortfall": _interval(
                0.025 + 0.009 * anchor_index, 0.045 + 0.011 * anchor_index
            ),
            "recovery_time": _interval(4.0 + 2.0 * anchor_index, 8.0 + 3.0 * anchor_index),
            "failure_probability": _interval(
                0.008 + 0.004 * anchor_index, 0.018 + 0.006 * anchor_index
            ),
            "tax": _interval(0.001 + 0.0003 * kind_index, 0.003 + 0.0005 * kind_index),
            "cost": _interval(0.0005 + 0.0005 * kind_index, 0.0015 + 0.001 * kind_index),
            "turnover": _interval(0.04 + 0.08 * kind_index, 0.08 + 0.12 * kind_index),
            "model_uncertainty": _interval(0.006 + 0.003 * kind_index, 0.012 + 0.005 * kind_index),
        }
        rows.append(
            {
                **identity,
                "feasibility_disposition": "infeasible" if index == 9 else "feasible",
                "joint_admission_disposition": (
                    "not_admitted" if index == 14 else "admitted"
                    if identity["candidate_kind"] == "trend_active"
                    else "not_applicable"
                ),
                "metrics": metrics,
            }
        )
    return tuple(rows)


def _canonical_sha256(value: Any) -> str:
    raw = json.dumps(
        value, allow_nan=False, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


SYNTHETIC_FIXTURE_SHA256 = (
    "42ba8b9f9a449232d241fa1896c23ac8e7016dd17b01f4fd65566a5fc864134f"
)


def _scores(candidate: Mapping[str, Any]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for metric in METRIC_ORDER:
        interval = candidate["metrics"][metric]
        lower, upper = interval["lower"], interval["upper"]
        if any(
            isinstance(value, bool) or not math.isfinite(float(value))
            for value in (lower, upper)
        ):
            raise AssertionError("frozen synthetic fixture contains a non-finite metric")
        if lower > upper:
            raise AssertionError("frozen synthetic fixture interval is reversed")
        scores[metric] = interval[METRIC_RULES[metric][1]]
    return scores


def _eligible(candidate: Mapping[str, Any]) -> bool:
    return candidate["feasibility_disposition"] == "feasible" and (
        candidate["candidate_kind"] != "trend_active"
        or candidate["joint_admission_disposition"] == "admitted"
    )


def _dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    weakly_no_worse = True
    strictly_better = False
    for metric in METRIC_ORDER:
        direction, _, comparison_tolerance, strict_tolerance = METRIC_RULES[metric]
        left_score, right_score = left["scores"][metric], right["scores"][metric]
        if direction == "maximize":
            weakly_no_worse &= left_score >= right_score - comparison_tolerance
            strictly_better |= left_score >= right_score + strict_tolerance
        else:
            weakly_no_worse &= left_score <= right_score + comparison_tolerance
            strictly_better |= left_score <= right_score - strict_tolerance
    return weakly_no_worse and strictly_better


def _pick(frontier: list[dict[str, Any]], role: str) -> dict[str, Any] | None:
    if role == "lowest_risk":
        return min(frontier, key=lambda row: (row["scores"]["volatility"], row["candidate_id"]))
    if role == "closest_current_target":
        within = [
            row
            for row in frontier
            if row["scores"]["volatility"] <= CURRENT_CEILING + CEILING_TOLERANCE
        ]
        if not within:
            return None
        return min(
            within,
            key=lambda row: (
                abs(row["scores"]["volatility"] - CURRENT_TARGET),
                row["candidate_id"],
            ),
        )
    if role == "highest_supported_risk":
        return min(frontier, key=lambda row: (-row["scores"]["volatility"], row["candidate_id"]))
    raise AssertionError(f"unknown frozen role: {role}")


def build_synthetic_diagnostics(
    fixture_id: str = SYNTHETIC_FIXTURE_ID,
    *,
    owner_profile_id: str = OWNER_PROFILE_ID,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Run deterministic Pareto diagnostics for the sole exact synthetic fixture."""

    if fixture_id != SYNTHETIC_FIXTURE_ID:
        raise ValueError("fixture_id is not an exact registered synthetic fixture identity")
    if owner_profile_id != OWNER_PROFILE_ID:
        raise ValueError("owner_profile_id differs from frozen owner identity")
    validate_foundation_bindings(repo_root=repo_root)
    fixture = _exact_synthetic_fixture()
    if _canonical_sha256(fixture) != SYNTHETIC_FIXTURE_SHA256:
        raise AssertionError("registered synthetic fixture identity differs")

    rows = [{**row, "scores": _scores(row)} for row in fixture]
    eligible = [row for row in rows if _eligible(row)]
    frontier = sorted(
        [
            row
            for row in eligible
            if not any(
                other is not row and _dominates(other, row) for other in eligible
            )
        ],
        key=lambda row: row["candidate_id"],
    )
    selected: set[str] = set()
    role_diagnostics: list[dict[str, Any]] = []
    for role in ROLE_ORDER:
        row = _pick(frontier, role) if frontier else None
        if row is None or row["candidate_id"] in selected:
            continue
        selected.add(row["candidate_id"])
        volatility = row["scores"]["volatility"]
        role_diagnostics.append(
            {
                "diagnostic_order": len(role_diagnostics) + 1,
                "diagnostic_role": role,
                "synthetic_candidate_id": row["candidate_id"],
                "synthetic_mandate_bucket": (
                    WITHIN_CEILING
                    if volatility <= CURRENT_CEILING + CEILING_TOLERANCE
                    else AMENDMENT_REQUIRED
                ),
                "synthetic_conservative_metric_values": dict(row["scores"]),
            }
        )
    frontier_ids = {row["candidate_id"] for row in frontier}
    return {
        "protocol": PROTOCOL,
        "artifact_class": "synthetic_diagnostics_only",
        "owner_evidence_eligible": False,
        "owner_profile_id": OWNER_PROFILE_ID,
        "synthetic_fixture_id": SYNTHETIC_FIXTURE_ID,
        "synthetic_fixture_sha256": SYNTHETIC_FIXTURE_SHA256,
        "candidate_universe": [dict(identity) for identity in CANDIDATE_LEDGER],
        "eligible_synthetic_candidate_count": len(eligible),
        "synthetic_pareto_candidate_ids": [row["candidate_id"] for row in frontier],
        "synthetic_dominated_candidate_ids": sorted(
            row["candidate_id"]
            for row in eligible
            if row["candidate_id"] not in frontier_ids
        ),
        "synthetic_role_diagnostics": role_diagnostics,
        "output_authority": dict(AUTHORITY),
    }


def build_owner_options_from_reviewed_evidence(
    *, owner_profile_id: str = OWNER_PROFILE_ID, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    """Reserved real build; intentionally uncallable pending reviewed artifacts."""

    del repo_root
    if owner_profile_id != OWNER_PROFILE_ID:
        raise ValueError("owner_profile_id differs from frozen owner identity")
    if not REAL_OWNER_OPTION_BUILD_ENABLED:
        raise RuntimeError(
            "real owner-option build is disabled pending concrete independently reviewed evidence"
        )
    if any(
        value is None
        for binding in REAL_EVIDENCE_BINDINGS.values()
        for value in binding.values()
    ):
        raise RuntimeError("real owner-option evidence bindings are not concretely configured")
    raise RuntimeError("real owner-option verifier is not implemented or callable")
