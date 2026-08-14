"""Validate owner acceptance of reconciliation methodology development."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.fund_policy.reconciliation_governance import (
    _bound_path,
    _load,
    _sha256,
    _verify_evidence,
    validate_reconciliation_protocol_proposal,
)


def validate_methodology_development_acceptance(
    path: Path, *, repo_root: Path, owner_profile_id: str
) -> dict[str, Any]:
    acceptance = _load(path)
    expected_top_level_keys = {
        "schema_version",
        "artifact",
        "owner_profile_id",
        "accepted_at",
        "accepted_timezone",
        "owner_decision_source",
        "prior_owner_identity_evidence",
        "accepted_proposal_reference",
        "accepted_proposal_sha256",
        "independent_review_reference",
        "independent_review_sha256",
        "owner_response",
        "acceptance_scope",
        "temporal_boundary",
        "controls",
    }
    if (
        set(acceptance) != expected_top_level_keys
        or
        acceptance.get("schema_version") != "1.0"
        or acceptance.get("artifact")
        != "stage2_reconciliation_methodology_development_owner_acceptance"
        or acceptance.get("owner_profile_id") != owner_profile_id
        or acceptance.get("owner_response") != "2. Accepted"
        or acceptance.get("acceptance_scope")
        != "locked methodology development and prospective data collection only"
    ):
        raise ValueError("methodology-development acceptance identity or scope is invalid")

    decision_source = acceptance.get("owner_decision_source") or {}
    if (
        decision_source
        != {
            "channel": "codex_task_owner_response",
            "verbatim_response": "2. Accepted",
            "authentication_level": (
                "procedural_owner_attestation_not_cryptographically_signed"
            ),
            "cryptographic_signature_present": False,
        }
        or decision_source["verbatim_response"] != acceptance["owner_response"]
    ):
        raise ValueError("methodology-development owner-decision provenance is invalid")

    identity_evidence = acceptance.get("prior_owner_identity_evidence") or {}
    if set(identity_evidence) != {"reference", "sha256"}:
        raise ValueError("prior owner identity evidence has unknown fields")
    _verify_evidence(repo_root, identity_evidence)
    identity = _load(_bound_path(repo_root, str(identity_evidence.get("reference"))))
    if (
        identity.get("artifact") != "stage_1_signed_completion_envelope"
        or identity.get("owner_profile_id") != owner_profile_id
        or identity.get("status") != "passed_owner_signed"
    ):
        raise ValueError("prior owner identity evidence is invalid")

    proposal_evidence = {
        "reference": acceptance.get("accepted_proposal_reference"),
        "sha256": acceptance.get("accepted_proposal_sha256"),
    }
    review_evidence = {
        "reference": acceptance.get("independent_review_reference"),
        "sha256": acceptance.get("independent_review_sha256"),
    }
    _verify_evidence(repo_root, proposal_evidence)
    _verify_evidence(repo_root, review_evidence)

    proposal_path = _bound_path(repo_root, str(proposal_evidence["reference"]))
    validate_reconciliation_protocol_proposal(
        proposal_path, repo_root=repo_root, owner_profile_id=owner_profile_id
    )
    review = _load(_bound_path(repo_root, str(review_evidence["reference"])))
    reviewed_proposal = [
        item
        for item in review.get("reviewed_artifacts", [])
        if item.get("reference") == proposal_evidence["reference"]
    ]
    if (
        review.get("artifact")
        != "stage2_reconciliation_governance_proposals_independent_review"
        or review.get("owner_profile_id") != owner_profile_id
        or review.get("final_disposition")
        != "clean_no_remaining_actionable_findings"
        or len(reviewed_proposal) != 1
        or reviewed_proposal[0].get("sha256") != _sha256(proposal_path)
    ):
        raise ValueError("methodology-development independent-review lineage is invalid")

    try:
        accepted_at = datetime.fromisoformat(str(acceptance.get("accepted_at")))
    except ValueError:
        raise ValueError("methodology-development acceptance timestamp is invalid") from None
    if accepted_at.tzinfo is None or accepted_at.utcoffset() is None:
        raise ValueError("methodology-development acceptance timestamp must be timezone-aware")
    if acceptance.get("accepted_timezone") != "Europe/Amsterdam":
        raise ValueError("methodology-development acceptance timezone is invalid")
    local_accepted_at = accepted_at.astimezone(ZoneInfo("Europe/Amsterdam"))
    if accepted_at.utcoffset() != local_accepted_at.utcoffset():
        raise ValueError("methodology-development acceptance offset is invalid")
    proposal_date = date.fromisoformat(str(_load(proposal_path).get("as_of_date")))
    review_date = date.fromisoformat(str(review.get("reviewed_at")))
    if local_accepted_at.date() < max(proposal_date, review_date):
        raise ValueError("methodology-development acceptance predates its evidence")

    temporal = acceptance.get("temporal_boundary") or {}
    expected_temporal_keys = {
        "first_complete_session_not_before_date",
        "window_close_rule",
        "freeze_artifact_required_within_business_days",
        "observations_after_boundary_eligible_for_development",
    }
    expected_start = (local_accepted_at.date() + timedelta(days=1)).isoformat()
    if (
        set(temporal) != expected_temporal_keys
        or temporal.get("first_complete_session_not_before_date") != expected_start
        or temporal.get("window_close_rule")
        != "first_date_on_which_both_252_common_return_intervals_and_365_calendar_days_are_complete"
        or temporal.get("freeze_artifact_required_within_business_days") != 1
        or temporal.get("observations_after_boundary_eligible_for_development") is not False
    ):
        raise ValueError("methodology-development acceptance boundary is invalid")

    controls = acceptance.get("controls") or {}
    expected_control_keys = {
        "methodology_development_accepted",
        "threshold_protocol_accepted",
        "historical_calibration_classified_as_pass",
        "candidate_admission_granted",
        "allocation_approved",
        "capital_deployment_authorized",
        "orders_authorized",
        "trades_authorized",
    }
    if (
        set(controls) != expected_control_keys
        or
        controls.get("methodology_development_accepted") is not True
        or controls.get("threshold_protocol_accepted") is not False
        or controls.get("historical_calibration_classified_as_pass") is not False
        or any(
            controls.get(key) is not False
            for key in (
                "candidate_admission_granted",
                "allocation_approved",
                "capital_deployment_authorized",
                "orders_authorized",
                "trades_authorized",
            )
        )
    ):
        raise ValueError("methodology-development acceptance controls are unsafe")
    return acceptance
