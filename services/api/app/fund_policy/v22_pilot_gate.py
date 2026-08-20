"""V22 learning-pilot and guardrail validation.

These validators make the real-pilot path executable without granting capital
authority from research artifacts. A filled pilot package can request an owner
decision; only an approved owner artifact can authorize the capped pilot budget.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SCHEMA_VERSION = "1.0"
IDEA_ID_RE = re.compile(r"^v22-[a-z0-9]+(?:-[a-z0-9]+)*$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

GUARDRAIL_AUTHORITY = {
    "risk_monitoring": True,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

PILOT_AUTHORITY = {
    "learning_pilot_review": True,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "allocation_beyond_pilot": False,
    "deployment_beyond_pilot": False,
    "orders": False,
    "trades": False,
}

GUARDRAIL_KEYS = {
    "schema_version",
    "artifact",
    "idea_id",
    "owner_profile_id",
    "authority",
    "limits",
    "no_trade_conditions",
    "course_correction",
}

LIMIT_KEYS = {
    "max_position_weight",
    "max_sleeve_weight",
    "max_loss_budget",
    "max_drawdown_review",
    "max_tracking_regret",
    "max_turnover",
    "max_spread",
    "max_illiquid_days",
}

COURSE_CORRECTION_KEYS = {
    "hold_conditions",
    "review_conditions",
    "freeze_conditions",
    "retire_conditions",
}

REQUIRED_NO_TRADE_CONDITIONS = {
    "missing_owner_authority",
    "stale_price",
    "missing_source_lineage",
    "failed_account_eligibility",
    "unresolved_tax_treatment",
    "breached_loss_budget",
}

PILOT_KEYS = {
    "schema_version",
    "artifact",
    "idea_id",
    "owner_profile_id",
    "status",
    "authority",
    "required_evidence",
    "pilot_design",
    "owner_decision",
    "post_decision_authority",
}

REQUIRED_EVIDENCE_KEYS = {
    "idea_evidence_sheet_reference",
    "mechanism_record_reference",
    "decision_contract_reference",
    "data_fitness_review_reference",
    "preregistration_reference",
    "historical_falsification_reference",
    "external_validity_reference",
    "prospective_ledger_declaration_reference",
    "portfolio_utility_report_reference",
    "guardrail_manifest_reference",
    "independent_review_reference",
}

PILOT_DESIGN_KEYS = {
    "pilot_objective",
    "why_paper_evidence_is_insufficient",
    "instrument_or_expression",
    "baseline_or_benchmark",
    "maximum_pilot_size",
    "maximum_loss_budget",
    "sunset_date",
    "review_cadence",
    "graduation_rule",
    "retirement_rule",
}

OWNER_DECISION_KEYS = {
    "owner_approval_required",
    "owner_approved",
    "owner_approval_reference",
    "owner_approval_sha256",
}

POST_DECISION_AUTHORITY = {
    "if_owner_approved_learning_pilot_authorized": "pilot_budget_only",
    "production_admission_authorized": False,
    "automatic_scaling_authorized": False,
    "separate_production_decision_required": True,
}


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _safe_relative_path(value: Any, *, require_nonempty: bool) -> bool:
    if not isinstance(value, str):
        return False
    if not value:
        return not require_nonempty
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _check_file_hash(
    issues: list[str], *, reference: Any, expected_sha256: Any, label: str
) -> None:
    if not _safe_relative_path(reference, require_nonempty=True):
        return
    if not SHA256_RE.fullmatch(str(expected_sha256 or "")):
        return
    path = REPO_ROOT / str(reference)
    if not path.is_file():
        issues.append(f"{label}_reference_missing")
        return
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected_sha256:
        issues.append(f"{label}_sha256_mismatch")


def _append_schema_issues(
    issues: list[str],
    *,
    label: str,
    actual: set[str],
    required: set[str],
) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def _validate_common_identity(
    issues: list[str], payload: Mapping[str, Any], *, artifact: str
) -> None:
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if payload.get("artifact") != artifact:
        issues.append("artifact_identity_differs")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if not IDEA_ID_RE.fullmatch(str(payload.get("idea_id") or "")):
        issues.append("invalid_idea_id")


def _validate_limit(
    issues: list[str],
    limits: Mapping[str, Any],
    field: str,
    *,
    require_final: bool,
    lower_exclusive: bool = False,
    upper: float | None = None,
) -> None:
    value = limits.get(field)
    if value is None and not require_final:
        return
    if not _is_finite_number(value):
        issues.append(f"limit_{field}_must_be_finite_number")
        return
    if lower_exclusive:
        if value <= 0:
            issues.append(f"limit_{field}_must_be_positive")
    elif value < 0:
        issues.append(f"limit_{field}_must_be_nonnegative")
    if upper is not None and value > upper:
        issues.append(f"limit_{field}_exceeds_maximum")


def validate_guardrail_manifest(
    payload: Mapping[str, Any], *, require_final: bool = False
) -> tuple[str, ...]:
    """Validate a guardrail manifest.

    ``require_final=False`` validates template-shaped drafts. ``require_final=True``
    validates a filled manifest that could be attached to a real-pilot package.
    """
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("guardrail_manifest_object_required",)

    _append_schema_issues(
        issues, label="guardrail", actual=set(payload), required=GUARDRAIL_KEYS
    )
    artifact = (
        "v22_guardrail_manifest" if require_final else str(payload.get("artifact") or "")
    )
    if require_final:
        _validate_common_identity(issues, payload, artifact=artifact)
    else:
        if payload.get("schema_version") != SCHEMA_VERSION:
            issues.append("unsupported_schema_version")
        if payload.get("artifact") not in {
            "v22_guardrail_manifest",
            "v22_guardrail_manifest_template",
        }:
            issues.append("artifact_identity_differs")
        if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
            issues.append("owner_profile_id_differs")
        idea_id = str(payload.get("idea_id") or "")
        if idea_id != "v22-..." and not IDEA_ID_RE.fullmatch(idea_id):
            issues.append("invalid_idea_id")

    if payload.get("authority") != GUARDRAIL_AUTHORITY:
        issues.append("guardrail_authority_widened_or_changed")

    limits = payload.get("limits")
    if not isinstance(limits, Mapping):
        issues.append("limits_object_required")
    else:
        _append_schema_issues(
            issues, label="limits", actual=set(limits), required=LIMIT_KEYS
        )
        _validate_limit(
            issues,
            limits,
            "max_position_weight",
            require_final=require_final,
            lower_exclusive=True,
            upper=1.0,
        )
        _validate_limit(
            issues,
            limits,
            "max_sleeve_weight",
            require_final=require_final,
            lower_exclusive=True,
            upper=1.0,
        )
        _validate_limit(
            issues,
            limits,
            "max_loss_budget",
            require_final=require_final,
            lower_exclusive=True,
        )
        _validate_limit(
            issues,
            limits,
            "max_drawdown_review",
            require_final=require_final,
            lower_exclusive=True,
            upper=1.0,
        )
        _validate_limit(
            issues,
            limits,
            "max_tracking_regret",
            require_final=require_final,
            lower_exclusive=True,
            upper=1.0,
        )
        _validate_limit(
            issues,
            limits,
            "max_turnover",
            require_final=require_final,
            lower_exclusive=True,
        )
        _validate_limit(
            issues,
            limits,
            "max_spread",
            require_final=require_final,
            lower_exclusive=True,
            upper=0.25,
        )
        _validate_limit(
            issues, limits, "max_illiquid_days", require_final=require_final
        )
        if _is_finite_number(limits.get("max_position_weight")) and _is_finite_number(
            limits.get("max_sleeve_weight")
        ):
            if limits["max_position_weight"] > limits["max_sleeve_weight"]:
                issues.append("limit_position_exceeds_sleeve")
        illiquid_days = limits.get("max_illiquid_days")
        if (
            require_final
            and _is_finite_number(illiquid_days)
            and int(illiquid_days) != illiquid_days
        ):
            issues.append("limit_max_illiquid_days_must_be_integer")

    no_trade_conditions = payload.get("no_trade_conditions")
    if not isinstance(no_trade_conditions, list) or any(
        not _is_nonempty_text(item) for item in no_trade_conditions
    ):
        issues.append("no_trade_conditions_must_be_string_list")
    else:
        missing = sorted(REQUIRED_NO_TRADE_CONDITIONS - set(no_trade_conditions))
        if missing:
            issues.append(f"no_trade_conditions_missing_required:{','.join(missing)}")

    course_correction = payload.get("course_correction")
    if not isinstance(course_correction, Mapping):
        issues.append("course_correction_object_required")
    else:
        _append_schema_issues(
            issues,
            label="course_correction",
            actual=set(course_correction),
            required=COURSE_CORRECTION_KEYS,
        )
        for key in COURSE_CORRECTION_KEYS:
            value = course_correction.get(key)
            if not isinstance(value, list) or any(
                not _is_nonempty_text(item) for item in value
            ):
                issues.append(f"course_correction_{key}_must_be_string_list")
            elif require_final and not value:
                issues.append(f"course_correction_{key}_must_be_nonempty_for_pilot")

    return tuple(issues)


def load_guardrail_manifest(
    path: Path, *, require_final: bool = False
) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_guardrail_manifest(payload, require_final=require_final)
    if issues:
        raise ValueError("; ".join(issues))
    return payload


def validate_learning_pilot_authorization(
    payload: Mapping[str, Any], *, require_owner_approved: bool = False
) -> tuple[str, ...]:
    """Validate a V22 learning-pilot authorization package.

    Draft packages request a decision and must not claim authorization. Approved
    packages must bind a non-empty owner approval reference and SHA-256.
    """
    issues: list[str] = []
    if not isinstance(payload, Mapping):
        return ("learning_pilot_authorization_object_required",)

    _append_schema_issues(
        issues, label="pilot", actual=set(payload), required=PILOT_KEYS
    )
    _validate_common_identity(
        issues, payload, artifact="v22_learning_pilot_authorization"
    )

    status = payload.get("status")
    allowed_statuses = {
        "owner_decision_required",
        "owner_approved",
        "rejected",
        "withdrawn",
    }
    if status not in allowed_statuses:
        issues.append("invalid_pilot_status")
    if payload.get("authority") != PILOT_AUTHORITY:
        issues.append("pilot_authority_widened_or_changed")

    evidence = payload.get("required_evidence")
    if not isinstance(evidence, Mapping):
        issues.append("required_evidence_object_required")
    else:
        _append_schema_issues(
            issues,
            label="required_evidence",
            actual=set(evidence),
            required=REQUIRED_EVIDENCE_KEYS,
        )
        for key in REQUIRED_EVIDENCE_KEYS:
            if not _safe_relative_path(evidence.get(key), require_nonempty=True):
                issues.append(
                    f"required_evidence_{key}_must_be_nonempty_safe_relative_path"
                )

    design = payload.get("pilot_design")
    if not isinstance(design, Mapping):
        issues.append("pilot_design_object_required")
    else:
        _append_schema_issues(
            issues, label="pilot_design", actual=set(design), required=PILOT_DESIGN_KEYS
        )
        for key in (
            "pilot_objective",
            "why_paper_evidence_is_insufficient",
            "instrument_or_expression",
            "baseline_or_benchmark",
            "sunset_date",
            "review_cadence",
            "graduation_rule",
            "retirement_rule",
        ):
            if not _is_nonempty_text(design.get(key)):
                issues.append(f"pilot_design_{key}_required")
        for key in ("maximum_pilot_size", "maximum_loss_budget"):
            if not _is_finite_number(design.get(key)) or design.get(key) <= 0:
                issues.append(f"pilot_design_{key}_must_be_positive_number")
        if _is_finite_number(design.get("maximum_pilot_size")) and _is_finite_number(
            design.get("maximum_loss_budget")
        ):
            if design["maximum_loss_budget"] > design["maximum_pilot_size"]:
                issues.append("pilot_design_loss_budget_exceeds_pilot_size")

    owner_decision = payload.get("owner_decision")
    if not isinstance(owner_decision, Mapping):
        issues.append("owner_decision_object_required")
    else:
        _append_schema_issues(
            issues,
            label="owner_decision",
            actual=set(owner_decision),
            required=OWNER_DECISION_KEYS,
        )
        if owner_decision.get("owner_approval_required") is not True:
            issues.append("owner_approval_required_must_be_true")
        approved = owner_decision.get("owner_approved")
        if not isinstance(approved, bool):
            issues.append("owner_approved_must_be_boolean")
        if require_owner_approved or status == "owner_approved":
            if approved is not True:
                issues.append("owner_approved_required_for_authorized_pilot")
            if not _safe_relative_path(
                owner_decision.get("owner_approval_reference"), require_nonempty=True
            ):
                issues.append("owner_approval_reference_must_be_nonempty_safe_relative_path")
            if not SHA256_RE.fullmatch(str(owner_decision.get("owner_approval_sha256") or "")):
                issues.append("owner_approval_sha256_required")
            _check_file_hash(
                issues,
                reference=owner_decision.get("owner_approval_reference"),
                expected_sha256=owner_decision.get("owner_approval_sha256"),
                label="owner_approval",
            )
        else:
            if approved is True:
                issues.append("draft_pilot_cannot_set_owner_approved_true")
    if payload.get("post_decision_authority") != POST_DECISION_AUTHORITY:
        issues.append("post_decision_authority_widened_or_changed")

    return tuple(issues)


def load_learning_pilot_authorization(
    path: Path, *, require_owner_approved: bool = False
) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_learning_pilot_authorization(
        payload, require_owner_approved=require_owner_approved
    )
    if issues:
        raise ValueError("; ".join(issues))
    return payload


__all__ = [
    "GUARDRAIL_AUTHORITY",
    "PILOT_AUTHORITY",
    "POST_DECISION_AUTHORITY",
    "REQUIRED_EVIDENCE_KEYS",
    "REQUIRED_NO_TRADE_CONDITIONS",
    "load_guardrail_manifest",
    "load_learning_pilot_authorization",
    "validate_guardrail_manifest",
    "validate_learning_pilot_authorization",
]
