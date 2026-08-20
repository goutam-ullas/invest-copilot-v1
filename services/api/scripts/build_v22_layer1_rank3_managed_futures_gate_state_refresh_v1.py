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


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-gate-state-refresh-v1-2026-08-20.md"

PRIOR_RUBRIC_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
DBMFE_CURRENCY_GATE_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-gate-update-v1-2026-08-20.json"
DBMFE_EXECUTION_PLAN_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
MFEH_TRANSLATION_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"
TAX_EVIDENCE_REQUEST_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.json"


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
        _gate("cost_tax_fit", "DEFER_BLOCKING", "Vehicle-specific Dutch tax and withholding response is not yet authenticated.", blocking=True),
        _gate("execution_liquidity_fit", "DEFER_BLOCKING", f"Execution/NAV gate status is {gate_status}; no eligible observations are available.", blocking=True),
        _gate("history_evidence_fit", "DEFER_NONBLOCKING", "Short history remains a confidence constraint, not a standalone rejection.", blocking=False),
        _gate("forward_ledger_readiness", "DEFER_BLOCKING", "Benchmark, funding, cost and course-correction rules are not sealed.", blocking=True),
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


def _mfeh_application(tax: Mapping[str, Any]) -> dict[str, Any]:
    tax_confirmed = tax["tax_gate_status"]["specialist_confirmed"]
    gates = [
        _gate("document_availability", "PASS_FOR_RESEARCH_ONLY", "Owner-approved controlled German-KID translation review reduces the English-KID hard blocker for research only.", blocking=False),
        _gate("identity_reconciliation", "DEFER_BLOCKING", "MFEH issuer, Deutsche Boerse/Xetra and IBKR identity reconciliation is still needed.", blocking=True),
        _gate("currency_hedge_fit", "PASS_FOR_RESEARCH_ONLY", "German KID and issuer semantics indicate EUR HP/passive hedged share-class behavior; identity still pending.", blocking=False),
        _gate("risk_disclosure_fit", "PASS", "German KID risk indicator 4/7 and four-year holding period are translated and bound.", blocking=False),
        _gate("cost_tax_fit", "DEFER_BLOCKING", "Vehicle-specific Dutch tax and withholding response is not yet authenticated.", blocking=True),
        _gate("execution_liquidity_fit", "DEFER_BLOCKING", "Prospective MFEH quote/depth and NAV-deviation evidence is not yet collected.", blocking=True),
        _gate("history_evidence_fit", "DEFER_NONBLOCKING", "Short history remains a confidence constraint, not a standalone rejection.", blocking=False),
        _gate("forward_ledger_readiness", "DEFER_BLOCKING", "Benchmark, funding, cost and course-correction rules are not sealed.", blocking=True),
    ]
    if tax_confirmed is not False:
        raise ValueError("tax gate unexpectedly confirmed")
    return {
        "subject_id": "managed-futures-imgp-mfeh",
        "symbol": "MFEH",
        "isin": "LU3359622902",
        "gate_results": gates,
        "blocking_open_gates": [gate["gate_id"] for gate in gates if gate["selection_blocking"]],
        "overall_status": "REOPENED_FOR_RESEARCH_NOT_SELECTED",
        "exact_product_selected": False,
    }


def build_artifact() -> dict[str, Any]:
    owner = _load_json(OWNER_DECISION_RECEIPT_PATH)
    currency = _load_json(DBMFE_CURRENCY_GATE_PATH)
    execution = _load_json(DBMFE_EXECUTION_PLAN_PATH)
    translation = _load_json(MFEH_TRANSLATION_REVIEW_PATH)
    tax = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    if owner["owner_responses"]["dbmfe_currency_policy_response"] != "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE":
        raise ValueError("DBMFE owner response missing")
    if currency["currency_gate_result"]["gate_status"] != "PASS_FOR_FUTURE_CONSIDERATION_ONLY":
        raise ValueError("DBMFE currency gate not passed")
    if translation["translation_review_result"]["translation_completed"] is not True:
        raise ValueError("MFEH translation review not complete")
    if execution["current_evidence_status"]["all_enabled_slots_gate_satisfied"] is not False:
        raise ValueError("DBMFE execution gate unexpectedly satisfied")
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
            "managed_futures_tax_evidence_request": _file_reference(TAX_EVIDENCE_REQUEST_PATH, "managed-futures tax evidence request"),
        },
        "applications": [
            _dbmfe_application(execution, tax),
            _mfeh_application(tax),
        ],
        "queue_decision": {
            "rank3_lane_status": "CONTINUE_DUE_DILIGENCE_NO_EXACT_PRODUCT_SELECTED",
            "next_workstream_priority": "DBMFE_EXECUTION_EVIDENCE_AND_MFEH_IDENTITY_RECONCILIATION",
            "reason": "Owner decisions reduce DBMFE currency and MFEH document blockers, but tax, execution and forward-ledger gates still block selection.",
            "capital_authority_present": False,
        },
        "interpretation": {
            "result_label": "OWNER_DECISIONS_INTEGRATED_NO_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE is now past the currency-fit blocker but still blocked by tax, execution evidence and forward-ledger readiness.",
                "MFEH is no longer hard-blocked solely by the missing English KID for research purposes, but still needs identity, tax and execution gates.",
                "No return ranking, backtest, after-tax ranking or product performance evidence was used.",
            ],
            "remaining_blockers": [
                "Collect DBMFE execution/NAV-deviation evidence over future pre-registered windows.",
                "Build MFEH issuer/exchange/IBKR identity reconciliation if the hedged route remains active.",
                "Obtain authenticated Dutch tax and withholding response.",
                "Seal forward ledger benchmark, funding, cost and course-correction rules before any pilot.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_decisions_integrated": True,
            "performance_or_return_inputs_used": False,
            "dbmfe_currency_gate_cleared": True,
            "mfeh_document_hard_block_reduced_for_research": True,
            "tax_gate_still_blocked": True,
            "execution_gate_still_blocked": True,
            "both_subjects_unselected": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Schedule or run the next valid DBMFE read-only evidence collection window; do not backfill missed windows.",
            "Build MFEH identity reconciliation from issuer, Deutsche Boerse/Xetra and IBKR read-only contract details.",
            "Wait for authenticated Dutch tax specialist response before after-tax ranking or vehicle-specific admission.",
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
