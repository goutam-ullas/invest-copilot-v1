"""Build the V22 Rank 3 managed-futures tax-deferral owner direction."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_managed_futures_tax_deferral_owner_direction as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-tax-deferral-owner-direction-v1-2026-08-20.md"
)

TAX_EVIDENCE_REQUEST_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.json"
)
OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
)
FORWARD_LEDGER_PREREGISTRATION_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-forward-ledger-preregistration-v1-2026-08-20.json"
)
EXECUTION_EVIDENCE_SCHEDULE_PATH = REPO_ROOT / (
    "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
)


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256_path(path), "role": role}


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _assert_no_authority(name: str, payload: Mapping[str, Any]) -> None:
    authority = payload.get("authority")
    if not isinstance(authority, Mapping):
        raise ValueError(f"{name} authority object missing")
    forbidden = {
        "after_tax_candidate_ranking",
        "tax_advice_claim",
        "exact_product_selection",
        "product_admission",
        "candidate_admission",
        "learning_pilot_authorization",
        "allocation",
        "deployment",
        "orders",
        "trades",
    }
    widened = sorted(key for key in forbidden if authority.get(key) is not False)
    if widened:
        raise ValueError(f"{name} unexpectedly authorizes: {', '.join(widened)}")


def build_artifact() -> dict[str, Any]:
    tax_request = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    owner_receipt = _load_json(OWNER_DECISION_RECEIPT_PATH)
    forward_ledger = _load_json(FORWARD_LEDGER_PREREGISTRATION_PATH)
    execution_schedule = _load_json(EXECUTION_EVIDENCE_SCHEDULE_PATH)
    for name, payload in (
        ("tax evidence request", tax_request),
        ("owner decision receipt", owner_receipt),
        ("forward ledger preregistration", forward_ledger),
    ):
        _assert_no_authority(name, payload)
    if tax_request["tax_gate_status"]["specialist_confirmed"] is not False:
        raise ValueError("tax request unexpectedly confirms specialist review")
    if tax_request["tax_gate_status"]["after_tax_candidate_ranking_authorized"] is not False:
        raise ValueError("tax request unexpectedly authorizes after-tax ranking")
    if owner_receipt["owner_responses"]["tax_specialist_action_response"] != "OWNER_ACKNOWLEDGES_TAX_SPECIALIST_ACTION_REQUIRED":
        raise ValueError("prior owner tax-action acknowledgement missing")
    if forward_ledger["interpretation"]["ledger_activated"] is not False:
        raise ValueError("forward ledger unexpectedly activated")
    if execution_schedule["controls"]["orders_authorized"] is not False:
        raise ValueError("execution schedule unexpectedly authorizes orders")

    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": dict(policy.AUTHORITY),
        "policy": dict(policy.POLICY),
        "input_references": {
            "managed_futures_tax_evidence_request": _file_reference(
                TAX_EVIDENCE_REQUEST_PATH,
                "vehicle-specific tax evidence request that remains available but not active",
            ),
            "owner_decision_receipt": _file_reference(
                OWNER_DECISION_RECEIPT_PATH,
                "prior owner acknowledgement that tax specialist action may be required",
            ),
            "managed_futures_forward_ledger_preregistration": _file_reference(
                FORWARD_LEDGER_PREREGISTRATION_PATH,
                "forward-ledger rules preserving tax boundary and no pilot activation",
            ),
            "execution_evidence_schedule": _file_reference(
                EXECUTION_EVIDENCE_SCHEDULE_PATH,
                "read-only DBMFE/MFEH execution-evidence schedule and controls",
            ),
        },
        "owner_direction": {
            "recorded_from_plain_english_chat": True,
            "owner_instruction": "DEFER_SPECIALIST_TAX_REVIEW_AND_CONTINUE_PRE_TAX_RESEARCH",
            "specialist_review_deferred": True,
            "deferred_not_cancelled": True,
            "assumption_scope": (
                "Specialist tax review is deferred as an active workstream. Managed-futures "
                "research may continue on pre-tax and clearly labeled provisional sensitivity "
                "terms only."
            ),
        },
        "tax_boundary": {
            "specialist_confirmed": False,
            "tax_advice_claimed": False,
            "after_tax_candidate_ranking_authorized": False,
            "vehicle_specific_tax_admission_authorized": False,
            "tax_gate_passed": False,
            "allowed_while_deferred": [
                "pre_tax_research_reporting",
                "clearly_labeled_provisional_after_tax_sensitivity",
                "execution_evidence_collection",
                "tax_question_refinement_without_specialist_submission",
            ],
            "blocked_while_deferred": [
                "after_tax_candidate_ranking",
                "vehicle_specific_tax_admission",
                "withholding_tax_treatment_admission",
                "tax_advice_claims",
                "exact_product_selection_based_on_after_tax_evidence",
            ],
            "reopen_triggers": [
                "owner requests after-tax ranking or vehicle-specific admission",
                "execution evidence clears and an exact-selection or pilot packet is otherwise ready",
                "tax law, account facts, fund structure or owner residency changes materially",
                "pilot design would create actual spend or trade authority",
            ],
        },
        "workstream_effect": {
            "active_priority": "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED",
            "inactive_priority": "SPECIALIST_TAX_REVIEW_UNTIL_OWNER_REOPENS",
            "allowed_next_work": [
                "collect only future due-window read-only execution/NAV-deviation evidence",
                "refresh gate-state with tax marked deferred but unresolved",
                "prepare execution-evidence reviews when minimum observation windows mature",
            ],
            "forbidden_next_work": [
                "after_tax_ranking",
                "exact_product_selection",
                "product_admission",
                "candidate_admission",
                "learning_pilot_authorization",
                "allocation",
                "deployment",
                "orders",
                "trades",
            ],
        },
        "interpretation": {
            "result_label": "TAX_REVIEW_DEFERRED_PRE_TAX_RESEARCH_CONTINUES",
            "tax_specialist_review_deferred": True,
            "tax_gate_satisfied": False,
            "after_tax_candidate_ranking_made": False,
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The owner has deferred specialist tax review as an active workstream.",
                "The tax gate remains unresolved; this is not a tax pass or tax advice.",
                "Research can continue on pre-tax execution evidence and clearly labeled provisional sensitivities.",
                "After-tax ranking, vehicle-specific admission and tax-sensitive exact selection remain blocked.",
            ],
            "remaining_blockers": [
                "Collect DBMFE execution/NAV-deviation evidence over future pre-registered windows.",
                "Collect MFEH execution/NAV-deviation evidence only when future due windows arrive.",
                "Reopen specialist tax review before any after-tax ranking, vehicle-specific admission or tax-sensitive pilot packet.",
                "Keep exact selection, admission, learning pilot, allocation, orders and trades closed.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_direction_recorded": True,
            "tax_specialist_review_deferred": True,
            "tax_advice_claimed": False,
            "tax_gate_passed": False,
            "after_tax_candidate_ranking_made": False,
            "vehicle_specific_tax_admission_authorized": False,
            "candidate_admission_or_allocation": False,
            "execution_evidence_work_may_continue": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Keep this tax-deferral direction bound into Rank 3 gate-state while execution evidence is the active workstream.",
            "Continue only future due-window read-only execution/NAV-deviation evidence collection.",
            "Do not submit or wait on specialist tax review unless the owner reopens it.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_tax_deferral_owner_direction(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Tax-Deferral Owner Direction",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        "- Specialist tax review is deferred, not completed or waived.",
        "- Research may continue on pre-tax execution evidence.",
        "- No after-tax ranking, tax advice, vehicle-specific admission, selection, pilot, allocation, order or trade authority exists.",
        "",
        "## Boundary",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["tax_boundary"]["blocked_while_deferred"])
    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_tax_deferral_owner_direction(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
