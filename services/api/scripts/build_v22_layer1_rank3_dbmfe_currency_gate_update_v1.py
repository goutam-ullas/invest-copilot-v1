"""Build the V22 Rank 3 DBMFE currency-gate update."""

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

from app.fund_policy import v22_layer1_rank3_dbmfe_currency_gate_update as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-gate-update-v1-2026-08-20.md"

CURRENCY_POLICY_MEMO_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-identity-reconciliation-v1-2026-08-20.json"
EXECUTION_NAV_PLAN_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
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


def build_artifact() -> dict[str, Any]:
    currency_memo = _load_json(CURRENCY_POLICY_MEMO_PATH)
    owner = _load_json(OWNER_DECISION_RECEIPT_PATH)
    identity = _load_json(IDENTITY_RECONCILIATION_PATH)
    execution = _load_json(EXECUTION_NAV_PLAN_PATH)
    tax = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    if owner["owner_responses"]["dbmfe_currency_policy_response"] != "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE":
        raise ValueError("owner did not accept DBMFE unhedged fit")
    if currency_memo["currency_facts"]["issuer_currency_hedged_flag"] is not False:
        raise ValueError("DBMFE no longer appears unhedged")
    if identity["identity_gate_result"]["core_identity_matched"] is not True:
        raise ValueError("DBMFE identity gate is not matched")
    if execution["current_evidence_status"]["all_enabled_slots_gate_satisfied"] is not False:
        raise ValueError("execution gate unexpectedly satisfied")
    if tax["tax_gate_status"]["specialist_confirmed"] is not False:
        raise ValueError("tax gate unexpectedly confirmed")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "dbmfe_currency_policy_decision_memo": _file_reference(
                CURRENCY_POLICY_MEMO_PATH,
                "DBMFE currency-policy decision request",
            ),
            "owner_decision_receipt": _file_reference(
                OWNER_DECISION_RECEIPT_PATH,
                "owner response accepting DBMFE unhedged fit for future consideration",
            ),
            "dbmfe_identity_reconciliation": _file_reference(
                IDENTITY_RECONCILIATION_PATH,
                "DBMFE issuer/exchange/IBKR identity reconciliation",
            ),
            "execution_nav_deviation_plan": _file_reference(
                EXECUTION_NAV_PLAN_PATH,
                "DBMFE execution/NAV-deviation plan, not yet evidence-sufficient",
            ),
            "managed_futures_tax_evidence_request": _file_reference(
                TAX_EVIDENCE_REQUEST_PATH,
                "managed-futures tax request, not yet specialist-confirmed",
            ),
        },
        "currency_gate_result": {
            "subject_id": "managed-futures-imgp-r-eur",
            "symbol": "DBMFE",
            "isin": "LU2951555403",
            "owner_response": "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
            "gate_id": "currency_hedge_fit",
            "gate_status": "PASS_FOR_FUTURE_CONSIDERATION_ONLY",
            "accepted_currency_risk": "UNHEDGED_USD_ACCOUNTING_CURRENCY_EXPOSURE_ACCEPTED_BY_OWNER_FOR_FUTURE_CONSIDERATION",
            "selection_blocking_after_update": False,
            "capital_authority_created": False,
        },
        "remaining_gate_stack": [
            "vehicle_specific_dutch_tax_and_withholding_confirmation",
            "prospective_execution_nav_deviation_evidence_sufficiency",
            "forward_ledger_benchmark_funding_cost_course_correction_preregistration",
            "exact_selection_update_after_all_required_gates",
        ],
        "interpretation": {
            "result_label": "DBMFE_CURRENCY_GATE_UPDATED_ONLY_NOT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The DBMFE currency blocker is cleared only for future consideration.",
                "The owner knowingly accepts the unhedged USD-accounting-currency exposure caveat.",
                "DBMFE still cannot be selected until tax, execution/NAV-deviation, forward-ledger and exact-selection gates pass.",
            ],
            "remaining_blockers": [
                "Authenticated Dutch tax and withholding response.",
                "Prospective executable quote/depth and NAV-deviation evidence sufficiency.",
                "Forward ledger benchmark, funding, cost and course-correction preregistration.",
                "Separate exact-selection and pilot authorization gates.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_currency_response_bound": True,
            "dbmfe_currency_gate_passed": True,
            "all_other_gates_preserved": True,
            "performance_or_return_inputs_used": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Refresh the managed-futures rubric only after the MFEH translation review and DBMFE execution schedule update are current.",
            "Continue collecting DBMFE execution/NAV-deviation evidence under read-only constraints.",
            "Keep the tax gate blocked until specialist evidence is received.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_currency_gate_update(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    gate = payload["currency_gate_result"]
    lines = [
        "# V22 Layer 1 Rank 3 DBMFE Currency-Gate Update",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        f"- Gate: {gate['gate_id']}",
        f"- Status: {gate['gate_status']}",
        f"- Owner response: {gate['owner_response']}",
        "",
        "The DBMFE unhedged currency caveat is accepted only for future consideration. All other gates remain required.",
        "",
        "## Boundary",
        "",
        "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
        "",
        "## Remaining Gate Stack",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["remaining_gate_stack"])
    lines.extend(["", "## Next Actions", ""])
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_currency_gate_update(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
