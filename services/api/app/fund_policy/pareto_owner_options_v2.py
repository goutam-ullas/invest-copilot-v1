"""Frozen-foundation Pareto owner-option construction protocol v2."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
PROTOCOL = "stage4_pareto_owner_options_prereg_v2"

BINDINGS = {
    "owner_profile": {
        "path": "services/api/config/fund_owners/pilot_project_owner_personal_fund.json",
        "sha256": "d96d94f8caba41a6682293db56750d8f5aaf7f4b91c92f9f1963faa70bf6df78",
    },
    "owner_direction": {
        "path": "docs/fund/stage4-hybrid-architecture-owner-direction-2026-08-08.json",
        "sha256": "0af3510962248e9e04ed0de3cbbe6ab0a8411d75f54d4a1dd0f158629e72641c",
    },
    "static_frontier": {
        "path": "docs/fund/stage4-static-risk-budget-frontier-prereg-v1-2026-08-08.json",
        "sha256": "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e",
    },
    "active_executor_v2": {
        "path": "docs/fund/stage4-active-overlay-executor-prereg-v2-2026-08-08.json",
        "sha256": "99d5fb9ce3a45340067a1977869568e52d82851e3603b8d2ef9cbd254b36d273",
    },
    "robust_optimizer_v2": {
        "path": "docs/fund/stage4-robust-frontier-optimizer-prereg-v2-2026-08-08.json",
        "sha256": "4cd4ee8cb13ccc6739182ecd3d046e6dc639bfdd732897625b47e5c7daef1666",
    },
    "active_return_lineage_v1": {
        "path": "docs/fund/stage4-active-return-lineage-prereg-v1-2026-08-08.json",
        "sha256": "e0901194a3338ea40e1cbc88332203d9a16aea815bbcaa8b08d8e728baf828d3",
    },
    "active_joint_inference_v2": {
        "path": "docs/fund/stage4-active-joint-inference-prereg-v2-2026-08-08.json",
        "sha256": "2fd2322b71b94b0e9b99e74a540498018f40868e95a800ed3c53d7af5cb109d3",
    },
    "rejected_v3_review": {
        "path": "docs/fund/stage4-hybrid-foundation-manifest-v3-independent-review-2026-08-08.json",
        "sha256": "7885cf4fb328fdc8eea7998f98de002bda0209be43bb9340aaaf199eba204d16",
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
            anchor_id if candidate_kind == "static_anchor" else f"{candidate_kind}__{anchor_id}"
        ),
        "candidate_kind": candidate_kind,
        "anchor_id": anchor_id,
    }
    for candidate_kind in CANDIDATE_KINDS
    for anchor_id in ANCHOR_IDS
)
CANDIDATE_BY_ID = {entry["candidate_id"]: entry for entry in CANDIDATE_LEDGER}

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
WITHIN_CEILING = "within_current_10_percent_ceiling"
AMENDMENT_REQUIRED = "mandate_amendment_required_above_10_percent_ceiling"
ROLE_ORDER = ("lowest_risk", "closest_current_target", "highest_supported_risk")

FEASIBILITY_DISPOSITIONS = ("feasible", "infeasible")
JOINT_ADMISSION_BY_KIND = {
    "static_anchor": ("not_applicable",),
    "robust_optimizer": ("not_applicable",),
    "trend_active": ("admitted", "not_admitted"),
}

AUTHORITY = {
    "outcome_access_authorized": False,
    "recommendation_authorized": False,
    "winner_selection_authorized": False,
    "policy_weights_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

_CANDIDATE_FIELDS = {
    "candidate_id",
    "candidate_kind",
    "anchor_id",
    "metric_lineage_sha256",
    "feasibility_disposition",
    "joint_admission_disposition",
    "metrics",
}
_LINEAGE_DOMAIN = "stage4-pareto-owner-options-v2|metric-lineage|2026-08-08|"


def validate_bound_foundation(*, repo_root: Path = REPO_ROOT) -> None:
    """Require the exact owner and rejected-foundation files bound by v2."""

    for binding_name, binding in BINDINGS.items():
        path = repo_root / binding["path"]
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"{binding_name} binding is unavailable") from exc
        if hashlib.sha256(raw).hexdigest() != binding["sha256"]:
            raise ValueError(f"{binding_name} binding differs")


def _number(value: Any, location: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{location} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{location} must be finite")
    return number


def _normalize_metrics(candidate_id: str, metrics: Any) -> dict[str, dict[str, float]]:
    if not isinstance(metrics, Mapping) or set(metrics) != set(METRIC_ORDER):
        raise ValueError(f"{candidate_id} must contain exactly the frozen metrics")
    normalized: dict[str, dict[str, float]] = {}
    for metric in METRIC_ORDER:
        interval = metrics[metric]
        if not isinstance(interval, Mapping) or set(interval) != {"lower", "upper"}:
            raise ValueError(f"{candidate_id}.{metric} must be a lower/upper interval")
        lower = _number(interval["lower"], f"{candidate_id}.{metric}.lower")
        upper = _number(interval["upper"], f"{candidate_id}.{metric}.upper")
        if lower > upper:
            raise ValueError(f"{candidate_id}.{metric} lower exceeds upper")
        normalized[metric] = {"lower": lower, "upper": upper}
    return normalized


def seal_metric_lineage(
    *,
    candidate_id: str,
    candidate_kind: str,
    anchor_id: str,
    metrics: Mapping[str, Any],
) -> str:
    """Seal normalized intervals to candidate, owner, and foundation identity."""

    normalized_metrics = _normalize_metrics(candidate_id, metrics)
    payload = {
        "anchor_id": anchor_id,
        "bindings": {name: binding["sha256"] for name, binding in BINDINGS.items()},
        "candidate_id": candidate_id,
        "candidate_kind": candidate_kind,
        "metrics": normalized_metrics,
        "owner_profile_id": OWNER_PROFILE_ID,
    }
    canonical = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return hashlib.sha256(_LINEAGE_DOMAIN.encode("ascii") + canonical).hexdigest()


def _is_eligible(candidate: Mapping[str, Any]) -> bool:
    if candidate["feasibility_disposition"] != "feasible":
        return False
    if candidate["candidate_kind"] == "trend_active":
        return candidate["joint_admission_disposition"] == "admitted"
    return candidate["joint_admission_disposition"] == "not_applicable"


def _exclusion_reason(candidate: Mapping[str, Any]) -> str | None:
    if candidate["feasibility_disposition"] != "feasible":
        return "infeasible"
    if candidate["candidate_kind"] == "trend_active" and candidate[
        "joint_admission_disposition"
    ] != "admitted":
        return "joint_admission_not_granted"
    return None


def _normalize(candidates: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    supplied = list(candidates)
    if len(supplied) != len(CANDIDATE_LEDGER):
        raise ValueError("candidate universe must contain exactly 15 entries")

    normalized_by_id: dict[str, dict[str, Any]] = {}
    for candidate in supplied:
        if not isinstance(candidate, Mapping) or set(candidate) != _CANDIDATE_FIELDS:
            raise ValueError("each candidate must contain exactly the frozen v2 fields")
        candidate_id = candidate["candidate_id"]
        if not isinstance(candidate_id, str) or candidate_id not in CANDIDATE_BY_ID:
            raise ValueError("candidate_id is not in the frozen candidate ledger")
        if candidate_id in normalized_by_id:
            raise ValueError("each frozen candidate must appear exactly once")

        expected = CANDIDATE_BY_ID[candidate_id]
        for identity_field in ("candidate_kind", "anchor_id"):
            if candidate[identity_field] != expected[identity_field]:
                raise ValueError(f"{candidate_id} {identity_field} differs from frozen ledger")

        feasibility = candidate["feasibility_disposition"]
        if feasibility not in FEASIBILITY_DISPOSITIONS:
            raise ValueError(f"{candidate_id} feasibility disposition is invalid")
        joint_admission = candidate["joint_admission_disposition"]
        if joint_admission not in JOINT_ADMISSION_BY_KIND[expected["candidate_kind"]]:
            raise ValueError(f"{candidate_id} joint-admission disposition is invalid")

        metrics = _normalize_metrics(candidate_id, candidate["metrics"])
        expected_lineage = seal_metric_lineage(
            candidate_id=candidate_id,
            candidate_kind=expected["candidate_kind"],
            anchor_id=expected["anchor_id"],
            metrics=metrics,
        )
        if candidate["metric_lineage_sha256"] != expected_lineage:
            raise ValueError(f"{candidate_id} metric lineage seal differs")

        scores = {
            metric: metrics[metric][METRIC_RULES[metric][1]] for metric in METRIC_ORDER
        }
        normalized_by_id[candidate_id] = {
            **expected,
            "metric_lineage_sha256": expected_lineage,
            "feasibility_disposition": feasibility,
            "joint_admission_disposition": joint_admission,
            "metrics": metrics,
            "scores": scores,
        }

    if set(normalized_by_id) != set(CANDIDATE_BY_ID):
        raise ValueError("candidate universe has a missing, extra, or substituted candidate")
    return [normalized_by_id[entry["candidate_id"]] for entry in CANDIDATE_LEDGER]


def _dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    weakly_no_worse = True
    strictly_better = False
    for metric in METRIC_ORDER:
        direction, _, comparison_tolerance, strict_tolerance = METRIC_RULES[metric]
        left_score = left["scores"][metric]
        right_score = right["scores"][metric]
        if direction == "maximize":
            weakly_no_worse &= left_score >= right_score - comparison_tolerance
            strictly_better |= left_score >= right_score + strict_tolerance
        else:
            weakly_no_worse &= left_score <= right_score + comparison_tolerance
            strictly_better |= left_score <= right_score - strict_tolerance
    return weakly_no_worse and strictly_better


def _pick(candidates: list[dict[str, Any]], role: str) -> dict[str, Any] | None:
    if role == "lowest_risk":
        return min(
            candidates,
            key=lambda item: (item["scores"]["volatility"], item["candidate_id"]),
        )
    if role == "closest_current_target":
        eligible = [
            item
            for item in candidates
            if item["scores"]["volatility"] <= CURRENT_CEILING + CEILING_TOLERANCE
        ]
        if not eligible:
            return None
        return min(
            eligible,
            key=lambda item: (
                abs(item["scores"]["volatility"] - CURRENT_TARGET),
                item["candidate_id"],
            ),
        )
    if role == "highest_supported_risk":
        return min(
            candidates,
            key=lambda item: (-item["scores"]["volatility"], item["candidate_id"]),
        )
    raise AssertionError(f"unknown frozen role: {role}")


def build_pareto_owner_options(
    candidates: Iterable[Mapping[str, Any]],
    *,
    owner_profile_id: str = OWNER_PROFILE_ID,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Construct descriptive options from the exact sealed 15-candidate ledger."""

    if owner_profile_id != OWNER_PROFILE_ID:
        raise ValueError("owner_profile_id differs from frozen owner identity")
    validate_bound_foundation(repo_root=repo_root)
    normalized = _normalize(candidates)
    eligible = [candidate for candidate in normalized if _is_eligible(candidate)]
    frontier = [
        candidate
        for candidate in eligible
        if not any(
            other is not candidate and _dominates(other, candidate) for other in eligible
        )
    ]
    frontier.sort(key=lambda item: item["candidate_id"])

    options: list[dict[str, Any]] = []
    selected: set[str] = set()
    for role in ROLE_ORDER:
        candidate = _pick(frontier, role) if frontier else None
        if candidate is None or candidate["candidate_id"] in selected:
            continue
        selected.add(candidate["candidate_id"])
        volatility = candidate["scores"]["volatility"]
        options.append(
            {
                "option_order": len(options) + 1,
                "role": role,
                "candidate_id": candidate["candidate_id"],
                "mandate_eligibility": (
                    WITHIN_CEILING
                    if volatility <= CURRENT_CEILING + CEILING_TOLERANCE
                    else AMENDMENT_REQUIRED
                ),
                "conservative_metric_values": {
                    metric: candidate["scores"][metric] for metric in METRIC_ORDER
                },
            }
        )

    frontier_ids = {candidate["candidate_id"] for candidate in frontier}
    return {
        "protocol": PROTOCOL,
        "owner_profile_id": OWNER_PROFILE_ID,
        "foundation_bindings": {
            name: dict(binding) for name, binding in BINDINGS.items()
        },
        "candidate_ledger": [
            {
                "candidate_id": candidate["candidate_id"],
                "candidate_kind": candidate["candidate_kind"],
                "anchor_id": candidate["anchor_id"],
                "metric_lineage_sha256": candidate["metric_lineage_sha256"],
                "feasibility_disposition": candidate["feasibility_disposition"],
                "joint_admission_disposition": candidate["joint_admission_disposition"],
                "pareto_eligible": _is_eligible(candidate),
                "exclusion_reason": _exclusion_reason(candidate),
            }
            for candidate in normalized
        ],
        "eligible_candidate_count": len(eligible),
        "excluded_candidate_ids": sorted(
            candidate["candidate_id"] for candidate in normalized if not _is_eligible(candidate)
        ),
        "options": options,
        "pareto_candidate_count": len(frontier),
        "dominated_candidate_ids": sorted(
            candidate["candidate_id"]
            for candidate in eligible
            if candidate["candidate_id"] not in frontier_ids
        ),
        "output_authority": dict(AUTHORITY),
    }
