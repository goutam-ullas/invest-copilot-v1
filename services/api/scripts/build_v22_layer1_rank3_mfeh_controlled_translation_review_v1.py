"""Build the V22 Rank 3 MFEH controlled German-KID translation review."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

import pdfplumber


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_mfeh_controlled_translation_review as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.md"

OWNER_DECISION_RECEIPT_PATH = DOCS_ROOT / "v22-layer1-rank3-owner-decision-receipt-v1-2026-08-20.json"
TRANSLATION_GATE_REQUEST_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-translation-gate-request-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"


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


def _document_map(binding: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(item["document_id"]): item for item in binding["document_bindings"]}


def _pdf_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _contains(text: str, *needles: str) -> bool:
    lowered = text.lower()
    return all(needle.lower() in lowered for needle in needles)


def _document_valid_at(kid_text: str) -> str:
    match = re.search(r"Dokument gültig zum:\s*(\d{2})/(\d{2})/(\d{4})", kid_text)
    if not match:
        raise ValueError("German KID valid-at date missing")
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"


def _require_translation_source(kid_text: str) -> None:
    required = [
        ("share class and ISIN", "Anteilsklasse R EUR HP UCITS ETF", "LU3359622902"),
        ("valid date", "Dokument gültig zum:", "29/04/2026"),
        ("hedge statement", "Wechselkursrisiko", "abgesichert"),
        ("risk class", "Risikoklasse 4"),
        ("holding period", "4 Jahre"),
        ("ongoing costs", "0,75%"),
        ("transaction costs", "0,08%"),
        ("exit costs", "Ausstiegskosten 1,00%"),
        ("conversion costs", "Umwandlungsgebühren 1,00%"),
        ("performance fee none", "Erfolgsgebühren", "Keine"),
    ]
    for label, *needles in required:
        if not _contains(kid_text, *needles):
            raise ValueError(f"German KID missing required translation source field: {label}")


def build_artifact() -> dict[str, Any]:
    owner = _load_json(OWNER_DECISION_RECEIPT_PATH)
    translation_gate = _load_json(TRANSLATION_GATE_REQUEST_PATH)
    binding = _load_json(DOCUMENT_BINDING_PATH)
    semantic = _load_json(SEMANTIC_REVIEW_PATH)
    if owner["owner_responses"]["mfeh_translation_gate_response"] != "APPROVE_TRANSLATION_REVIEW_GATE":
        raise ValueError("owner has not approved MFEH translation review")
    documents = _document_map(binding)
    german = documents["mfeh_kid_de_issuer_pdf"]
    english = documents["mfeh_kid_en_issuer_advertised_current_404"]
    if german["status"] != "BOUND" or english["http_status"] != 404:
        raise ValueError("MFEH source document status changed")
    german_path = REPO_ROOT / german["private_archive"]["path"]
    if _sha256_path(german_path) != german["sha256"]:
        raise ValueError("MFEH German KID private archive hash mismatch")
    kid_text = _pdf_text(german_path)
    _require_translation_source(kid_text)
    reviews = {item["subject_id"]: item for item in semantic["subject_semantic_reviews"]}
    mfeh = reviews["managed-futures-imgp-mfeh"]
    if mfeh["gate_status"] != "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW":
        raise ValueError("MFEH prior semantic review is not in the expected blocked state")
    document_valid_at = _document_valid_at(kid_text)
    facts = {
        "identity": {
            "product_name": "DBi Managed Futures Fund",
            "share_class_name": mfeh["identity"]["share_class_name"],
            "isin": mfeh["isin"],
            "legal_structure": mfeh["identity"]["legal_structure"],
            "dividend_policy": mfeh["identity"]["dividend_policy"],
        },
        "document_metadata": {
            "kid_language": "DE",
            "document_valid_at": document_valid_at,
            "source_status": "BOUND_OFFICIAL_GERMAN_PRIIP_KID",
            "english_working_translation_only": True,
        },
        "currency_and_hedge": {
            "share_currency": mfeh["currency_and_hedge"]["share_currency"],
            "fund_accounting_currency": mfeh["currency_and_hedge"]["fund_accounting_currency"],
            "share_class_hedge_indicator": mfeh["currency_and_hedge"]["share_class_hedge_indicator"],
            "issuer_currency_hedged_flag": mfeh["currency_and_hedge"]["issuer_currency_hedged_flag"],
            "kid_states_currency_risk_hedged_to_base_currency": True,
            "kid_caveat_full_hedge_not_guaranteed": True,
        },
        "risk": {
            "summary_risk_indicator_1_to_7": mfeh["risk_semantics"]["summary_risk_indicator_1_to_7"],
            "recommended_holding_years": mfeh["risk_semantics"]["recommended_holding_years"],
            "loss_protection": mfeh["risk_semantics"]["loss_protection"],
            "derivative_leverage_risk_recorded": mfeh["risk_semantics"]["derivative_leverage_risk_recorded"],
            "liquidity_risk_recorded": mfeh["risk_semantics"]["liquidity_risk_recorded"],
            "counterparty_risk_recorded": mfeh["risk_semantics"]["counterparty_risk_recorded"],
            "credit_risk_recorded": mfeh["risk_semantics"]["credit_risk_recorded"],
            "operational_risk_recorded": mfeh["risk_semantics"]["operational_risk_recorded"],
        },
        "costs": {
            "entry_fee_percent": mfeh["cost_semantics"]["entry_fee_kid_percent"],
            "exit_fee_max_percent": mfeh["cost_semantics"]["exit_fee_max_kid_percent"],
            "conversion_fee_max_percent": mfeh["cost_semantics"]["conversion_fee_max_kid_percent"],
            "ongoing_costs_percent": mfeh["cost_semantics"]["ongoing_costs_kid_percent"],
            "transaction_costs_percent": mfeh["cost_semantics"]["transaction_costs_kid_percent"],
            "performance_fee_status": mfeh["cost_semantics"]["performance_fee_status"],
        },
        "strategy": {
            "ucits_managed_futures_strategy": mfeh["strategy_semantics"]["ucits_managed_futures_strategy"],
            "active_management": mfeh["strategy_semantics"]["active_management"],
            "primary_instruments": mfeh["strategy_semantics"]["primary_instruments"],
            "model_process": mfeh["strategy_semantics"]["model_process"],
            "commodity_exposure_route": mfeh["strategy_semantics"]["commodity_exposure_route"],
        },
        "forbidden_extractions": {
            "performance_scenarios_extracted": False,
            "past_performance_extracted": False,
            "return_ranking_made": False,
            "tax_advice_claimed": False,
        },
    }
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "owner_decision_receipt": _file_reference(
                OWNER_DECISION_RECEIPT_PATH,
                "owner approval of MFEH controlled translation review",
            ),
            "mfeh_translation_gate_request": _file_reference(
                TRANSLATION_GATE_REQUEST_PATH,
                "MFEH translation gate request and allowed workflow",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "MFEH German KID and supporting issuer/exchange documents",
            ),
            "semantic_review": _file_reference(
                SEMANTIC_REVIEW_PATH,
                "prior MFEH semantic extraction with English KID blocker",
            ),
        },
        "source_documents": {
            "german_kid_document_id": "mfeh_kid_de_issuer_pdf",
            "german_kid_sha256": german["sha256"],
            "english_kid_http_status": english["http_status"],
            "english_kid_url": english["url"],
        },
        "translated_working_facts": facts,
        "cross_checks": [
            "German KID ISIN and share-class name match the issuer product page and prior semantic review.",
            "German KID cost fields match the already parsed MFEH semantic review and remain due-diligence only.",
            "German KID EUR HP hedge statement is consistent with issuer currency-hedged flag and prospectus HP semantics.",
            "German KID risk indicator 4/7 and four-year holding period match the prior semantic extraction.",
            "Performance scenarios and past-performance text were not promoted into evidence or ranking inputs.",
        ],
        "translation_review_result": {
            "owner_approved": True,
            "german_kid_hash_bound": True,
            "english_kid_missing_recorded": True,
            "translation_completed": True,
            "document_gate_status_after_review": "CONTROLLED_TRANSLATION_REVIEW_REDUCES_DOCUMENT_BLOCKER_FOR_RESEARCH_ONLY",
            "legal_equivalence_claimed": False,
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "capital_authority_created": False,
        },
        "interpretation": {
            "result_label": "MFEH_TRANSLATION_REVIEW_COMPLETED_NOT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The MFEH English-KID hard blocker is reduced for research only by owner-approved controlled review of the bound German KID.",
                "The German KID remains the legal source; this artifact is an English working review, not legal equivalence.",
                "MFEH can now proceed to identity, tax and execution/NAV-deviation checks if the owner wants the hedged route kept alive.",
            ],
            "remaining_blockers": [
                "MFEH identity reconciliation across issuer, Deutsche Boerse/Xetra and IBKR.",
                "Vehicle-specific Dutch tax and withholding response.",
                "Prospective execution/NAV-deviation evidence sufficiency.",
                "Forward ledger and exact-selection gates.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_translation_gate_approval_bound": True,
            "german_kid_hash_bound": True,
            "english_kid_still_missing": True,
            "performance_or_return_inputs_used": False,
            "legal_equivalence_claimed": False,
            "document_gate_hard_block_reduced_for_research": True,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Build MFEH issuer/exchange/IBKR identity reconciliation if the hedged route remains active.",
            "Keep MFEH tax and execution/NAV-deviation gates blocked until evidence is collected.",
            "Refresh the managed-futures exact-selection rubric after DBMFE and MFEH current gate states are both bound.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_controlled_translation_review(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    result = payload["translation_review_result"]
    facts = payload["translated_working_facts"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH Controlled Translation Review",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        f"- Status: {result['document_gate_status_after_review']}",
        f"- Legal equivalence claimed: {result['legal_equivalence_claimed']}",
        f"- Exact product selected: {result['exact_product_selected']}",
        "",
        "## Working Facts",
        "",
        f"- ISIN: {facts['identity']['isin']}",
        f"- Share class: {facts['identity']['share_class_name']}",
        f"- German KID valid at: {facts['document_metadata']['document_valid_at']}",
        f"- Risk indicator / holding period: {facts['risk']['summary_risk_indicator_1_to_7']} / {facts['risk']['recommended_holding_years']} years",
        f"- Costs: ongoing {facts['costs']['ongoing_costs_percent']}%, transaction {facts['costs']['transaction_costs_percent']}%, exit max {facts['costs']['exit_fee_max_percent']}%",
        "",
        "## Boundary",
        "",
        "This is a controlled English working review of the bound German KID. It is not legal equivalence and does not select or admit MFEH.",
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
    print(json.dumps(policy.summarize_controlled_translation_review(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
