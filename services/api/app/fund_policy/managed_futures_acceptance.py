"""Validate owner acceptance of a managed-futures paper-only evidence refresh."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.fund_policy.reconciliation_governance import (
    _bound_path,
    _load,
    _sha256,
    _verify_evidence,
    validate_managed_futures_refresh_proposal,
)


EXPECTED_ACCEPTED_AT = "2026-08-05T19:18:38+02:00"
EXPECTED_BINDINGS = {
    "identity": {
        "reference": "docs/fund/stage1-signed-completion-2026-08-04.json",
        "sha256": "f281d15b3b2c9be23e5df7194db6b378f5c67ebf1d3cc620fe6658a620a41a7f",
    },
    "proposal": {
        "reference": "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-proposal-2026-08-05.json",
        "sha256": "a6d07a2d72b6ef590bbb2768fbced66caa1e0d454c4676378badf35191235df3",
    },
    "review": {
        "reference": "docs/fund/stage2-reconciliation-governance-proposals-independent-review-2026-08-05.json",
        "sha256": "3127220c86b70f8b14b51fc895e3c010c4f5e6240953348c2c2b519d04542e66",
    },
    "superseded": {
        "reference": "docs/fund/stage2-managed-futures-paper-only-acceptance-2026-08-04.json",
        "sha256": "bd1a5e10d59853f5b19e785244bdf6cba25430c3ff0e31ffabe246ad8a3df303",
    },
}
EXPECTED_CANDIDATE_STATUSES = {
    "managed-futures-imgp-mfeh": "paper_only_too_young_quote_bar_proxy_not_execution_evidence",
    "managed-futures-imgp-r-eur": "paper_only_short_history_unhedged_quote_bar_proxy_not_execution_evidence",
    "managed-futures-man-trend-dny-h-eur": "paper_only_nonlisted_data_and_dealing_route_unresolved",
}


def _require_exact_keys(payload: dict[str, Any], expected: set[str], label: str) -> None:
    if set(payload) != expected:
        raise ValueError(f"{label} contains unknown or missing fields")


def validate_managed_futures_refresh_acceptance(
    path: Path, *, repo_root: Path, owner_profile_id: str,
    market_data_rebind_authorization: dict[str, Any] | None = None,
) -> dict[str, Any]:
    acceptance = _load(path)
    expected_keys = {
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
        "superseded_acceptance_reference",
        "superseded_acceptance_sha256",
        "owner_response",
        "acceptance_scope",
        "candidate_disposition",
        "controls",
    }
    if (
        set(acceptance) != expected_keys
        or acceptance.get("schema_version") != "1.0"
        or acceptance.get("artifact")
        != "stage2_managed_futures_paper_only_evidence_refresh_owner_acceptance"
        or acceptance.get("owner_profile_id") != owner_profile_id
        or acceptance.get("owner_response") != "accepted"
        or acceptance.get("acceptance_scope")
        != "refreshed managed-futures evidence binding with research and paper monitoring only at zero deployable weight"
    ):
        raise ValueError("managed-futures refresh acceptance identity or scope is invalid")

    decision_source = acceptance.get("owner_decision_source") or {}
    if decision_source != {
        "channel": "codex_task_owner_response",
        "verbatim_response": (
            "Accepted the refreshed managed-futures evidence binding while preserving "
            "its paper-only, zero-weight status."
        ),
        "authentication_level": (
            "procedural_owner_attestation_not_cryptographically_signed"
        ),
        "cryptographic_signature_present": False,
    }:
        raise ValueError("managed-futures refresh decision provenance is invalid")

    identity_evidence = acceptance.get("prior_owner_identity_evidence") or {}
    if set(identity_evidence) != {"reference", "sha256"}:
        raise ValueError("managed-futures owner identity evidence has unknown fields")
    _verify_evidence(repo_root, identity_evidence)
    if identity_evidence != EXPECTED_BINDINGS["identity"]:
        raise ValueError("managed-futures owner identity evidence is not canonically bound")
    identity = _load(_bound_path(repo_root, str(identity_evidence.get("reference"))))
    _require_exact_keys(identity, {
        "schema_version", "artifact", "owner_profile_id", "statement_date", "signed_at",
        "status", "deployable_capital", "bound_artifacts", "limitations", "controls",
    }, "managed-futures prior owner identity evidence")
    identity_controls = identity.get("controls") or {}
    _require_exact_keys(identity_controls, {
        "broker_sync_performed", "database_mutation_performed", "orders_created",
        "trades_authorized", "capital_deployment_authorized",
    }, "managed-futures prior owner identity controls")
    if (
        identity.get("artifact") != "stage_1_signed_completion_envelope"
        or identity.get("owner_profile_id") != owner_profile_id
        or identity.get("status") != "passed_owner_signed"
        or any(identity_controls.values())
    ):
        raise ValueError("managed-futures prior owner identity evidence is invalid")

    proposal_evidence = {
        "reference": acceptance.get("accepted_proposal_reference"),
        "sha256": acceptance.get("accepted_proposal_sha256"),
    }
    review_evidence = {
        "reference": acceptance.get("independent_review_reference"),
        "sha256": acceptance.get("independent_review_sha256"),
    }
    superseded_evidence = {
        "reference": acceptance.get("superseded_acceptance_reference"),
        "sha256": acceptance.get("superseded_acceptance_sha256"),
    }
    for evidence in (proposal_evidence, review_evidence, superseded_evidence):
        _verify_evidence(repo_root, evidence)
    if (
        proposal_evidence != EXPECTED_BINDINGS["proposal"]
        or review_evidence != EXPECTED_BINDINGS["review"]
        or superseded_evidence != EXPECTED_BINDINGS["superseded"]
    ):
        raise ValueError("managed-futures refresh acceptance is not canonically bound")

    proposal_path = _bound_path(repo_root, str(proposal_evidence["reference"]))
    proposal = validate_managed_futures_refresh_proposal(
        proposal_path, repo_root=repo_root, owner_profile_id=owner_profile_id,
        market_data_rebind_authorization=market_data_rebind_authorization,
    )
    _require_exact_keys(proposal, {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "decision_change", "proposed_decision", "superseded_acceptance",
        "current_evidence", "candidate_disposition", "unchanged_admission_requirements",
        "owner_decision_requested", "controls",
    }, "managed-futures refresh proposal")
    proposal_controls = proposal.get("controls") or {}
    _require_exact_keys(proposal_controls, {
        "proposal_only", "research_accepted_by_this_artifact",
        "candidate_admission_granted", "capital_deployment_authorized",
        "orders_authorized", "trades_authorized",
    }, "managed-futures refresh proposal controls")
    if proposal.get("superseded_acceptance") != {
        "reference": superseded_evidence["reference"],
        "sha256": superseded_evidence["sha256"],
        "reason_for_refresh": (
            "three_mutable_supporting_artifacts_evolved_after_the_original_owner_decision"
        ),
    }:
        raise ValueError("managed-futures superseded acceptance lineage is invalid")

    review = _load(_bound_path(repo_root, str(review_evidence["reference"])))
    _require_exact_keys(review, {
        "schema_version", "artifact", "reviewed_at", "owner_profile_id", "reviewer",
        "reviewed_artifacts", "review_rounds", "final_disposition", "verification",
        "controls",
    }, "managed-futures refresh review")
    review_controls = review.get("controls") or {}
    _require_exact_keys(review_controls, {
        "owner_acceptance_recorded", "methodology_development_accepted",
        "threshold_protocol_accepted", "candidate_admission_granted",
        "capital_deployment_authorized", "orders_authorized", "trades_authorized",
    }, "managed-futures refresh review controls")
    if any(review_controls.values()):
        raise ValueError("managed-futures refresh review controls are unsafe")

    superseded = _load(_bound_path(repo_root, str(superseded_evidence["reference"])))
    _require_exact_keys(superseded, {
        "schema_version", "artifact", "as_of_date", "accepted_at", "owner_profile_id",
        "decision_provenance", "decision", "definition", "permitted_uses",
        "deployment_policy", "admission_requirements", "current_candidates", "evidence",
        "controls",
    }, "superseded managed-futures acceptance")
    _require_exact_keys(superseded.get("deployment_policy") or {}, {
        "deployable_weight", "capital_allocation_permitted",
        "proxy_return_may_select_live_policy",
    }, "superseded managed-futures deployment policy")
    _require_exact_keys(superseded.get("controls") or {}, {
        "research_accepted", "candidate_admitted", "capital_deployment_authorized",
        "trade_execution_authorized",
    }, "superseded managed-futures controls")
    if (
        type((superseded.get("deployment_policy") or {}).get("deployable_weight")) is not int
        or (superseded.get("deployment_policy") or {}).get("deployable_weight") != 0
        or (superseded.get("deployment_policy") or {}).get("capital_allocation_permitted") is not False
        or (superseded.get("deployment_policy") or {}).get("proxy_return_may_select_live_policy") is not False
        or (superseded.get("controls") or {}).get("research_accepted") is not True
        or any((superseded.get("controls") or {}).get(key) is not False for key in (
            "candidate_admitted", "capital_deployment_authorized", "trade_execution_authorized"
        ))
    ):
        raise ValueError("superseded managed-futures acceptance controls are unsafe")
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
        raise ValueError("managed-futures refresh review lineage is invalid")

    try:
        accepted_at = datetime.fromisoformat(str(acceptance.get("accepted_at")))
    except ValueError:
        raise ValueError("managed-futures refresh acceptance timestamp is invalid") from None
    if accepted_at.tzinfo is None or accepted_at.utcoffset() is None:
        raise ValueError("managed-futures refresh timestamp must be timezone-aware")
    if acceptance.get("accepted_at") != EXPECTED_ACCEPTED_AT:
        raise ValueError("managed-futures refresh acceptance is not bound to the owner event timestamp")
    if acceptance.get("accepted_timezone") != "Europe/Amsterdam":
        raise ValueError("managed-futures refresh acceptance timezone is invalid")
    local_accepted_at = accepted_at.astimezone(ZoneInfo("Europe/Amsterdam"))
    if accepted_at.utcoffset() != local_accepted_at.utcoffset():
        raise ValueError("managed-futures refresh acceptance offset is invalid")
    if local_accepted_at.date() < max(
        date.fromisoformat(str(proposal.get("as_of_date"))),
        date.fromisoformat(str(review.get("reviewed_at"))),
    ):
        raise ValueError("managed-futures refresh acceptance predates its evidence")

    candidates = acceptance.get("candidate_disposition") or []
    proposal_candidates = proposal.get("candidate_disposition") or []
    for item in proposal_candidates:
        _require_exact_keys(
            item, {"instrument_id", "isin", "status", "deployable_weight"},
            "managed-futures proposal candidate",
        )
    if (
        candidates != proposal_candidates
        or len(candidates) != len(EXPECTED_CANDIDATE_STATUSES)
        or {item.get("instrument_id"): item.get("status") for item in candidates}
        != EXPECTED_CANDIDATE_STATUSES
        or any(
            set(item) != {"instrument_id", "isin", "status", "deployable_weight"}
            or type(item.get("deployable_weight")) is not int
            or item.get("deployable_weight") != 0
            for item in candidates
        )
    ):
        raise ValueError("managed-futures refresh candidates are not exactly paper-only zero-weight")

    controls = acceptance.get("controls") or {}
    expected_control_keys = {
        "refreshed_research_evidence_binding_accepted",
        "paper_monitoring_permitted",
        "candidate_admission_granted",
        "allocation_approved",
        "capital_deployment_authorized",
        "orders_authorized",
        "trades_authorized",
    }
    if (
        set(controls) != expected_control_keys
        or controls.get("refreshed_research_evidence_binding_accepted") is not True
        or controls.get("paper_monitoring_permitted") is not True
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
        raise ValueError("managed-futures refresh acceptance controls are unsafe")
    return acceptance
