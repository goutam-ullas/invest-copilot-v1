"""Build the V22 Rank 3 owner-decision receipt."""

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

from app.fund_policy import v22_layer1_rank3_owner_decision_receipt as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.md"

CURRENCY_POLICY_MEMO_PATH = DOCS_ROOT / "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
TRANSLATION_GATE_REQUEST_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-translation-gate-request-v1-2026-08-20.json"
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
    currency = _load_json(CURRENCY_POLICY_MEMO_PATH)
    translation = _load_json(TRANSLATION_GATE_REQUEST_PATH)
    tax = _load_json(TAX_EVIDENCE_REQUEST_PATH)
    currency_options = currency["owner_decision_request"]["allowed_owner_responses"]
    translation_options = translation["translation_gate_request"]["allowed_owner_responses"]
    if "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE" not in currency_options:
        raise ValueError("DBMFE accepted-unhedged owner option missing")
    if "APPROVE_TRANSLATION_REVIEW_GATE" not in translation_options:
        raise ValueError("MFEH translation approval option missing")
    if tax["tax_gate_status"]["specialist_confirmed"] is not False:
        raise ValueError("tax specialist status unexpectedly already confirmed")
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
                "DBMFE owner currency-policy decision request",
            ),
            "mfeh_translation_gate_request": _file_reference(
                TRANSLATION_GATE_REQUEST_PATH,
                "MFEH owner translation-review gate request",
            ),
            "managed_futures_tax_evidence_request": _file_reference(
                TAX_EVIDENCE_REQUEST_PATH,
                "DBMFE/MFEH tax-specialist evidence request",
            ),
        },
        "owner_responses": {
            "recorded_from_plain_english_chat": True,
            "dbmfe_currency_policy_response": "C_ACCEPT_UNHEDGED_FIT_FOR_FUTURE_SELECTION_GATE",
            "mfeh_translation_gate_response": "APPROVE_TRANSLATION_REVIEW_GATE",
            "tax_specialist_action_response": "OWNER_ACKNOWLEDGES_TAX_SPECIALIST_ACTION_REQUIRED",
        },
        "gate_effects": {
            "dbmfe_currency_gate_effect": "MAY_PASS_CURRENCY_FIT_IN_DOWNSTREAM_GATE_NO_SELECTION",
            "mfeh_translation_gate_effect": "MAY_BUILD_CONTROLLED_TRANSLATION_REVIEW_NO_LEGAL_EQUIVALENCE",
            "tax_gate_effect": "SPECIALIST_REQUEST_ACTION_ACKNOWLEDGED_TAX_GATE_STILL_BLOCKED",
        },
        "interpretation": {
            "result_label": "OWNER_DECISIONS_RECORDED_RESEARCH_GATE_EFFECTS_ONLY",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE unhedged currency fit is accepted only for future consideration and only if every other gate passes.",
                "MFEH translation review is approved, but the German KID remains the legal source and no English-document equivalence is inferred.",
                "The owner acknowledges the tax-specialist action; tax treatment remains unconfirmed until an authenticated specialist response is received.",
            ],
            "remaining_blockers": [
                "DBMFE execution/NAV-deviation evidence sufficiency.",
                "Authenticated Dutch tax and withholding response for DBMFE and MFEH.",
                "Forward ledger benchmark, funding, costs and course-correction preregistration.",
                "Exact selection, admission and pilot authorization remain separate future gates.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_decisions_recorded": True,
            "dbmfe_unhedged_fit_accepted_for_future_consideration": True,
            "mfeh_translation_review_approved": True,
            "tax_specialist_action_acknowledged": True,
            "all_other_gates_preserved": True,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Build the DBMFE currency-policy gate update with no selection authority.",
            "Build the controlled MFEH German-KID translation review with discrepancy controls.",
            "Keep the tax gate blocked until an authenticated specialist response is supplied.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_owner_decision_receipt(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    responses = payload["owner_responses"]
    lines = [
        "# V22 Layer 1 Rank 3 Owner Decision Receipt",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Recorded Decisions",
        "",
        f"- DBMFE currency: {responses['dbmfe_currency_policy_response']}",
        f"- MFEH translation: {responses['mfeh_translation_gate_response']}",
        f"- Tax action: {responses['tax_specialist_action_response']}",
        "",
        "## Boundary",
        "",
        "These decisions open research gates only. No product is selected, no candidate is admitted, and no capital, order or trade authority exists.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_owner_decision_receipt(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
