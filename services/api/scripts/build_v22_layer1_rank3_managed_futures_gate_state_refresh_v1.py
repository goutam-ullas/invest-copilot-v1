"""Build the V22 Rank 3 managed-futures gate-state refresh."""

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

from app.fund_policy import v22_layer1_rank3_managed_futures_gate_state_refresh as policy  # noqa: E402
from app.fund_policy import v22_layer1_rank3_managed_futures_forward_ledger_preregistration as ledger_policy  # noqa: E402
from app.fund_policy import v22_layer1_rank3_managed_futures_tax_deferral_owner_direction as tax_deferral_policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-gate-state-refresh-v1-2026-08-20.md"

PRIOR_RUBRIC_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
DBMFE_CURRENCY_GATE_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-gate-update-v1-2026-08-20.json"
DBMFE_EXECUTION_PLAN_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
MFEH_TRANSLATION_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"
MFEH_IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-identity-reconciliation-v1-2026-08-20.json"
MFEH_EXECUTION_PLAN_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-execution-nav-deviation-plan-v1-2026-08-20.json"
MFEH_SCHEDULE_ACTIVATION_AUTH_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-schedule-activation-owner-authorization-v1-2026-08-20.json"
TAX_EVIDENCE_REQUEST_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.json"
TAX_DEFERRAL_OWNER_DIRECTION_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-tax-deferral-owner-direction-v1-2026-08-20.json"
)
FORWARD_LEDGER_PREREGISTRATION_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-forward-ledger-preregistration-v1-2026-08-20.json"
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


def _gate(gate_id: str, status: str, basis: str, *, blocking: bool) -> dict[str, Any]:
    return {
        "gate_id": gate_id,
        "status": status,
        "evidence_basis": basis,
        "selection_blocking": blocking,
    }


def _dbmfe_application(execution: Mapping[str, Any], tax: Mapping[str, Any]) -> dict[str, Any]:
    gate_status = execution["current_evidence_status"]["execution_gate_status"]
    tax_confirmed = tax["tax_gate_status"]["specialist_confirmed"]
    gates = [
        _gate("document_availability", "PASS", "DBMFE English KID, factsheet, prospectus, issuer and exchange documents are bound.", blocking=False),
        _gate("identity_reconciliation", "PASS", "DBMFE issuer, Euronext and IBKR identity reconciliation is bound with venue caveats.", blocking=False),
        _gate("currency_hedge_fit", "PASS", "Owner accepted unhedged DBMFE fit for future consideration only.", blocking=False),
        _gate("risk_disclosure_fit", "PASS", "KID risk indicator 4/7 and four-year holding-period semantics are recorded.", blocking=False),
        _gate(
            "cost_tax_fit",
            "DEFER_BLOCKING",
            (
                "Owner deferred specialist tax review; tax gate remains unresolved and "
                "after-tax ranking or vehicle-specific admission stays blocked."
            ),
            blocking=True,
        ),
        _gate("execution_liquidity_fit", "DEFER_BLOCKING", f"Execution/NAV gate status is {gate_status}; no eligible observations are available.", blocking=True),
        _gate("history_evidence_fit", "DEFER_NONBLOCKING", "Short history remains a confidence constraint, not a standalone rejection.", blocking=False),
        _gate(
            "forward_ledger_readiness",
            "PASS_FOR_RESEARCH_ONLY",
            (
                "Benchmark, funding, cost and course-correction rules are preregistered; "
                "actual ledger activation still requires exact selection, tax, execution "
                "evidence, owner pilot authorization and owner capital/risk sizing."
            ),
            blocking=False,
        ),
    ]
    if tax_confirmed is not False:
        raise ValueError("tax gate unexpectedly confirmed")
    return {
        "subject_id": "managed-futures-imgp-r-eur",
        "symbol": "DBMFE",
        "isin": "LU2951555403",
        "gate_results": gates,
        "blocking_open_gates": [gate["gate_id"] for gate in gates if gate["selection_blocking"]],
        "overall_status": "ACTIVE_RESEARCH_NOT_SELECTED",
        "exact_product_selected": False,
    }


def _mfeh_application(
    identity: Mapping[str, Any],
    execution: Mapping[str, Any],
    activation: Mapping[str, Any],
    tax: Mapping[str, Any],
) -> dict[str, Any]:
    tax_confirmed = tax["tax_gate_status"]["specialist_confirmed"]
    identity_result = identity["identity_gate_result"]
    preflight = activation["registry_preflight_state"]
    if identity_result["core_identity_matched"] is not True:
        raise ValueError("MFEH identity reconciliation not matched")
    if identity_result["exact_product_selected"] is not False:
        raise ValueError("MFEH identity reconciliation selected a product")
    if activation["owner_authorization"]["owner_response"] != "YES_ACTIVATE_MFEH_READ_ONLY_SCHEDULE_COLLECTION_ALONGSIDE_DBMFE":
        raise ValueError("MFEH schedule activation owner approval missing")
    if activation["decision_effects"]["mfeh_added_to_read_only_schedule"] is not True:
        raise ValueError("MFEH schedule activation config not prepared")
    if preflight["runtime_scheduler_validation_passed"] is not True:
        raise ValueError("MFEH registry preflight did not pass")
    gates = [
        _gate("document_availability", "PASS_FOR_RESEARCH_ONLY", "Owner-approved controlled German-KID translation review reduces the English-KID hard blocker for research only.", blocking=False),
        _gate("identity_reconciliation", "PASS", "MFEH issuer, Deutsche Boerse/Xetra, registry and IBKR lineage match by ISIN, symbol, currency and broker contract, with translation and venue caveats retained.", blocking=False),
        _gate("currency_hedge_fit", "PASS_FOR_RESEARCH_ONLY", "German KID, issuer fields and identity reconciliation support EUR HP/passive hedged share-class behavior for research only.", blocking=False),
        _gate("risk_disclosure_fit", "PASS", "German KID risk indicator 4/7 and four-year holding period are translated and bound.", blocking=False),
        _gate(
            "cost_tax_fit",
            "DEFER_BLOCKING",
            (
                "Owner deferred specialist tax review; tax gate remains unresolved and "
                "after-tax ranking or vehicle-specific admission stays blocked."
            ),
            blocking=True,
        ),
        _gate(
            "execution_liquidity_fit",
            "DEFER_BLOCKING",
            (
                "MFEH schedule activation is owner-approved and registry preflight "
                f"is {preflight['status']}; no eligible MFEH observations are "
                "available yet."
            ),
            blocking=True,
        ),
        _gate("history_evidence_fit", "DEFER_NONBLOCKING", "Short history remains a confidence constraint, not a standalone rejection.", blocking=False),
        _gate(
            "forward_ledger_readiness",
            "PASS_FOR_RESEARCH_ONLY",
            (
                "Benchmark, funding, cost and course-correction rules are preregistered; "
                "actual ledger activation still requires exact selection, tax, execution "
                "evidence, owner pilot authorization and owner capital/risk sizing."
            ),
            blocking=False,
        ),
    ]
    if tax_confirmed is not False:
        raise ValueError("tax gate unexpectedly confirmed")
    return {
        "subject_id": "managed-futures-imgp-mfeh",
        "symbol": "MFEH",
        "isin": "LU3359622902",
        "gate_results": gates,
        "blocking_open_gates": [gate["gate_id"] for gate in gates if gate["selection_blocking"]],
        "overall_status": "ACTIVE_RESEARCH_NOT_SELECTED",
        "exact_product_selected": False,
    }


def build_artifact() -> dict[str, Any]:
    owner = _load_json(OWNER_DECISION_RECEIPT_PATH)
    currency = _load_json(DBMFE_CURRENCY_GATE_PATH)
    execution = _load_json(DBMFE_EXECUTION_PLAN_PATH)
    translation = _load_json(MFEH_TRANSLATION_REVIEW_PATH)
    mfeh_identity = _load_json(MFEH_IDENTITY_RECONCILIATION_PATH)
    mfeh_execution = _load_json(MFEH_EXECUTION_PLAN_PATH)
    mfeh_activation = _load_json(MFEH_SCHEDULE_ACTIVATION_AUTH_PATH)
    tax = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    tax_deferral = _load_json(TAX_DEFERRAL_OWNER_DIRECTION_PATH)
    forward_ledger = _load_json(FORWARD_LEDGER_PREREGISTRATION_PATH)
    if owner["owner_responses"]["dbmfe_currency_policy_response"] != "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE":
        raise ValueError("DBMFE owner response missing")
    if currency["currency_gate_result"]["gate_status"] != "PASS_FOR_FUTURE_CONSIDERATION_ONLY":
        raise ValueError("DBMFE currency gate not passed")
    if translation["translation_review_result"]["translation_completed"] is not True:
        raise ValueError("MFEH translation review not complete")
    if mfeh_identity["identity_gate_result"]["core_identity_matched"] is not True:
        raise ValueError("MFEH identity reconciliation not complete")
    if mfeh_activation["decision_effects"]["mfeh_added_to_read_only_schedule"] is not True:
        raise ValueError("MFEH schedule activation not recorded")
    if execution["current_evidence_status"]["all_enabled_slots_gate_satisfied"] is not False:
        raise ValueError("DBMFE execution gate unexpectedly satisfied")
    ledger_issues = ledger_policy.validate_forward_ledger_preregistration(forward_ledger)
    if ledger_issues:
        raise ValueError(f"forward ledger preregistration invalid: {ledger_issues}")
    if forward_ledger["interpretation"]["forward_ledger_rules_sealed"] is not True:
        raise ValueError("forward ledger rules are not sealed")
    if forward_ledger["interpretation"]["ledger_activated"] is not False:
        raise ValueError("forward ledger unexpectedly activated")
    tax_deferral_issues = tax_deferral_policy.validate_tax_deferral_owner_direction(tax_deferral)
    if tax_deferral_issues:
        raise ValueError(f"tax deferral owner direction invalid: {tax_deferral_issues}")
    if tax_deferral["interpretation"]["tax_specialist_review_deferred"] is not True:
        raise ValueError("tax specialist review deferral missing")
    if tax_deferral["interpretation"]["tax_gate_satisfied"] is not False:
        raise ValueError("tax gate unexpectedly satisfied")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "input_references": {
            "prior_exact_selection_rubric": _file_reference(PRIOR_RUBRIC_PATH, "pre-owner-decision exact-selection rubric"),
            "owner_decision_receipt": _file_reference(OWNER_DECISION_RECEIPT_PATH, "owner decisions on DBMFE currency, MFEH translation and tax action"),
            "dbmfe_currency_gate_update": _file_reference(DBMFE_CURRENCY_GATE_PATH, "DBMFE currency gate update"),
            "dbmfe_execution_nav_deviation_plan": _file_reference(DBMFE_EXECUTION_PLAN_PATH, "DBMFE execution/NAV-deviation evidence state"),
            "mfeh_controlled_translation_review": _file_reference(MFEH_TRANSLATION_REVIEW_PATH, "MFEH controlled translation review"),
            "mfeh_identity_reconciliation": _file_reference(MFEH_IDENTITY_RECONCILIATION_PATH, "MFEH issuer/exchange/IBKR identity reconciliation"),
            "mfeh_execution_nav_deviation_plan": _file_reference(MFEH_EXECUTION_PLAN_PATH, "MFEH execution/NAV-deviation schedule draft and NAV probe"),
            "mfeh_schedule_activation_owner_authorization": _file_reference(MFEH_SCHEDULE_ACTIVATION_AUTH_PATH, "owner-approved MFEH read-only schedule activation with registry preflight pass"),
            "managed_futures_tax_evidence_request": _file_reference(TAX_EVIDENCE_REQUEST_PATH, "managed-futures tax evidence request"),
            "managed_futures_tax_deferral_owner_direction": _file_reference(
                TAX_DEFERRAL_OWNER_DIRECTION_PATH,
                "owner direction deferring specialist tax review while preserving tax boundaries",
            ),
            "managed_futures_forward_ledger_preregistration": _file_reference(
                FORWARD_LEDGER_PREREGISTRATION_PATH,
                "managed-futures forward-ledger benchmark/funding/cost/course-correction preregistration",
            ),
        },
        "applications": [
            _dbmfe_application(execution, tax),
            _mfeh_application(mfeh_identity, mfeh_execution, mfeh_activation, tax),
        ],
        "queue_decision": {
            "rank3_lane_status": "CONTINUE_DUE_DILIGENCE_NO_EXACT_PRODUCT_SELECTED",
            "next_workstream_priority": "MANAGED_FUTURES_EXECUTION_EVIDENCE_TAX_REVIEW_DEFERRED",
            "reason": "Owner deferred specialist tax review, so active Rank 3 work moves to future due-window execution evidence while tax-sensitive ranking and admission remain blocked.",
            "capital_authority_present": False,
        },
        "interpretation": {
            "result_label": "OWNER_DECISIONS_INTEGRATED_NO_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE is now past the currency-fit blocker but still blocked by tax and execution evidence.",
                "MFEH is past document and identity blockers for research only, with translation and venue caveats retained.",
                "MFEH schedule activation is owner-approved and registry preflight now passes, but future observations are still required.",
                "Forward-ledger benchmark, funding, cost and course-correction rules are sealed for research only; ledger activation remains closed.",
                "Tax specialist review is deferred by owner direction; tax remains unresolved and blocks after-tax ranking or vehicle-specific admission.",
                "Both routes remain blocked by execution evidence and by unresolved tax for tax-sensitive selection/admission.",
                "No return ranking, backtest, after-tax ranking or product performance evidence was used.",
            ],
            "remaining_blockers": [
                "Collect DBMFE execution/NAV-deviation evidence over future pre-registered windows.",
                "Collect MFEH execution/NAV-deviation evidence only when future due windows arrive.",
                "Reopen specialist tax review before any after-tax ranking, vehicle-specific admission or tax-sensitive pilot packet.",
                "Prepare a separate owner exact-selection and learning-pilot packet only after tax and execution evidence gates clear.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_decisions_integrated": True,
            "performance_or_return_inputs_used": False,
            "dbmfe_currency_gate_cleared": True,
            "mfeh_document_hard_block_reduced_for_research": True,
            "mfeh_identity_gate_cleared": True,
            "mfeh_execution_nav_plan_bound": True,
            "mfeh_schedule_activation_approved": True,
            "mfeh_registry_preflight_passed": True,
            "tax_gate_still_blocked": True,
            "tax_specialist_review_deferred_by_owner": True,
            "execution_gate_still_blocked": True,
            "forward_ledger_rules_sealed": True,
            "both_subjects_unselected": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Schedule or run the next valid DBMFE read-only evidence collection window; do not backfill missed windows.",
            "Collect MFEH only in future valid read-only evidence windows; do not backfill missed windows.",
            "Keep specialist tax review deferred unless the owner reopens it; keep all tax-sensitive rankings and admissions blocked.",
            "Use the sealed forward-ledger rules only in a later owner-authorized exact-selection/pilot packet.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_gate_state_refresh(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    applications = {item["subject_id"]: item for item in payload["applications"]}
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Gate-State Refresh",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        "- No product is selected.",
        "- No candidate is admitted.",
        "- No capital, order or trade authority exists.",
        "",
        f"- DBMFE: {applications['managed-futures-imgp-r-eur']['overall_status']}",
        f"- MFEH: {applications['managed-futures-imgp-mfeh']['overall_status']}",
        f"- Next workstream: {payload['queue_decision']['next_workstream_priority']}",
        "",
        "## Remaining Blockers",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["interpretation"]["remaining_blockers"])
    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_gate_state_refresh(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
