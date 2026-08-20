"""Build the V22 Rank 3 managed-futures semantic-review receipt."""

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

from app.fund_policy import v22_layer1_rank3_managed_futures_semantic_review as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.md"

RANK3_INTAKE_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256_path(path),
        "role": role,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _bound_documents(binding: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    output: dict[str, Mapping[str, Any]] = {}
    for item in binding["document_bindings"]:
        if item["status"] == "BOUND":
            archive = item["private_archive"]
            path = REPO_ROOT / archive["path"]
            if not path.is_file():
                raise FileNotFoundError(path)
            if _sha256_path(path) != item["sha256"]:
                raise ValueError(f"{item['document_id']} private archive hash mismatch")
            output[item["document_id"]] = item
    return output


def _pdf_text(document: Mapping[str, Any]) -> str:
    archive = document["private_archive"]
    path = REPO_ROOT / archive["path"]
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _html_text(document: Mapping[str, Any]) -> str:
    archive = document["private_archive"]
    path = REPO_ROOT / archive["path"]
    return path.read_text(encoding="utf-8", errors="replace")


def _issuer_fund_object(document: Mapping[str, Any]) -> dict[str, Any]:
    html = _html_text(document)
    match = re.search(r"const fund = (\{.*?\}) \|\| \[\];", html, re.S)
    if not match:
        raise ValueError(f"{document['document_id']} fund object missing")
    payload = json.loads(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError("issuer fund object must be JSON object")
    return payload


def _contains(text: str, *needles: str) -> bool:
    lowered = text.lower()
    return all(needle.lower() in lowered for needle in needles)


def _percent_from_decimal(value: Any) -> float:
    return round(float(value) * 100.0, 4)


def _doc_used(documents: Mapping[str, Mapping[str, Any]], document_id: str) -> dict[str, str]:
    doc = documents[document_id]
    return {
        "document_id": document_id,
        "role": str(doc["role"]),
        "sha256": str(doc["sha256"]),
        "status": str(doc["status"]),
    }


def _common_strategy(prospectus_text: str, factsheet_text: str) -> dict[str, Any]:
    required_checks = [
        _contains(prospectus_text, "long-term capital appreciation", "managed futures"),
        _contains(prospectus_text, "futures contracts", "forward contracts"),
        _contains(prospectus_text, "Dynamic Beta Engine"),
        _contains(factsheet_text, "actively managed", "SG CTA Index"),
    ]
    if not all(required_checks):
        raise ValueError("strategy semantic checks failed")
    return {
        "ucits_managed_futures_strategy": True,
        "active_management": True,
        "sg_cta_comparison_only": True,
        "long_short_asset_classes": [
            "equity indices",
            "fixed income or rates",
            "currencies",
            "commodities through eligible instruments",
        ],
        "primary_instruments": ["futures contracts", "forward contracts", "structured financial instruments", "high quality debt/cash instruments"],
        "commodity_exposure_route": "up to 20% via eligible structured financial products according to the prospectus",
        "model_process": "Dynamic Beta Engine maps recent managed-futures alternative-fund behavior to liquid long/short derivative exposures",
        "does_not_invest_in_managed_futures_alternative_funds": True,
    }


def _risk_from_kid(kid_text: str) -> dict[str, Any]:
    if not (_contains(kid_text, "4 out of 7") or _contains(kid_text, "Risikoklasse 4")):
        raise ValueError("risk indicator 4 not found in KID")
    if not (_contains(kid_text, "4 years") or _contains(kid_text, "4 Jahre")):
        raise ValueError("4-year recommended holding period not found in KID")
    return {
        "summary_risk_indicator_1_to_7": 4,
        "recommended_holding_years": 4,
        "loss_protection": "NO_CAPITAL_PROTECTION_KID",
        "derivative_leverage_risk_recorded": _contains(kid_text, "Derivative") or _contains(kid_text, "Derivaten"),
        "liquidity_risk_recorded": _contains(kid_text, "Liquidity risk") or _contains(kid_text, "Liquiditätsrisiko"),
        "counterparty_risk_recorded": _contains(kid_text, "Counterparty risk") or _contains(kid_text, "Ausfallrisiko"),
        "credit_risk_recorded": _contains(kid_text, "Credit risk") or _contains(kid_text, "Kreditrisiko"),
        "operational_risk_recorded": _contains(kid_text, "Operational risk") or _contains(kid_text, "Operationelles Risiko"),
    }


def _costs_from_sources(fund_object: Mapping[str, Any], kid_text: str, factsheet_text: str) -> dict[str, Any]:
    if not (_contains(kid_text, "0.75%") or _contains(kid_text, "0,75%")):
        raise ValueError("KID ongoing cost 0.75% not found")
    if not (_contains(kid_text, "0.08%") or _contains(kid_text, "0,08%")):
        raise ValueError("KID transaction cost 0.08% not found")
    if "Management Fees 0.55%" not in factsheet_text:
        raise ValueError("factsheet management fee 0.55% not found")
    return {
        "management_fee_factsheet_percent": _percent_from_decimal(fund_object["management_fee"]),
        "ongoing_costs_kid_percent": 0.75,
        "transaction_costs_kid_percent": 0.08,
        "entry_fee_kid_percent": 0.0,
        "exit_fee_max_kid_percent": _percent_from_decimal(fund_object["maximum_redemption_fees"]),
        "conversion_fee_max_kid_percent": _percent_from_decimal(fund_object["maximum_switching_fees"]),
        "performance_fee_status": "NO_PERFORMANCE_FEE_IDENTIFIED_FOR_R_CLASS_IN_BOUND_KID_AND_PROSPECTUS",
        "prospectus_max_r_management_fee_percent": 0.75,
        "ranking_use_status": "DUE_DILIGENCE_ONLY_NO_AFTER_TAX_RANKING",
    }


def _implementation_semantics(factsheet_text: str, portfolio_hash: str, listing_status: str) -> dict[str, Any]:
    if not _contains(factsheet_text, "Liquidity Daily", "Settlement TD+2"):
        raise ValueError("factsheet liquidity/settlement fields missing")
    return {
        "ucits_etf_share_class": True,
        "subscription_redemption_liquidity": "Daily",
        "settlement_cycle": "TD+2",
        "exchange_listing_evidence_status": listing_status,
        "portfolio_composition_bound": True,
        "exposure_types_in_portfolio_composition": [
            "futures",
            "structured products",
            "US Treasury bills",
            "futures margin",
        ],
        "execution_evidence_required": "read-only contract reconciliation plus prospective executable quotes/depth/fill/NAV-deviation evidence",
    }


def _review_dbmfe(documents: Mapping[str, Mapping[str, Any]], prospectus_text: str) -> dict[str, Any]:
    product = documents["dbmfe_product_page_issuer_html"]
    kid = documents["dbmfe_kid_en_issuer_pdf"]
    factsheet = documents["dbmfe_factsheet_en_issuer_pdf"]
    portfolio = documents["dbmfe_portfolio_composition_issuer_pdf"]
    fund = _issuer_fund_object(product)
    kid_text = _pdf_text(kid)
    factsheet_text = _pdf_text(factsheet)
    if fund["currency_hedged"] != "0":
        raise ValueError("DBMFE issuer currency_hedged flag expected 0")
    return {
        "subject_id": "managed-futures-imgp-r-eur",
        "symbol": "DBMFE",
        "isin": "LU2951555403",
        "standing": "unselected_due_diligence_subject",
        "documents_used": [
            _doc_used(documents, "dbmfe_product_page_issuer_html"),
            _doc_used(documents, "dbmfe_kid_en_issuer_pdf"),
            _doc_used(documents, "dbmfe_factsheet_en_issuer_pdf"),
            _doc_used(documents, "dbmfe_portfolio_composition_issuer_pdf"),
            _doc_used(documents, "dbmfe_euronext_listing_html"),
            _doc_used(documents, "imgp_prospectus_en_sg_shared_pdf"),
        ],
        "identity": {
            "issuer_product_name": fund["sub_fund_name"],
            "share_class_name": fund["share_class_name"],
            "share_class_inception": fund["share_class_inception"],
            "share_currency": fund["currency"],
            "dividend_policy": fund["dividend_policy"],
            "legal_structure": fund["legal_structure"],
            "issuer_currency_hedged_flag": False,
            "bloomberg_code": fund["bloomberg_code"],
            "registered_locations": fund["registered_locations"],
        },
        "currency_and_hedge": {
            "fund_accounting_currency": "USD",
            "share_currency": fund["currency"],
            "share_class_hedge_indicator": "NONE_IDENTIFIED_IN_SHARE_CLASS_NAME_OR_ISSUER_FLAG",
            "issuer_currency_hedged_flag": False,
            "prospectus_hp_definition_found": True,
            "conclusion": "EUR share/trading currency is not treated as EUR hedging; underlying fund accounting currency is USD and DBMFE issuer flag is unhedged.",
        },
        "strategy_semantics": _common_strategy(prospectus_text, factsheet_text),
        "risk_semantics": _risk_from_kid(kid_text),
        "cost_semantics": _costs_from_sources(fund, kid_text, factsheet_text),
        "implementation_semantics": _implementation_semantics(
            factsheet_text,
            str(portfolio["sha256"]),
            "Euronext listing page bound for LU2951555403 / DBMFE",
        ),
        "blockers": [
            "EUR share class is not hedged; size/risk budget must decide whether unhedged USD-accounting-currency exposure is acceptable.",
            "Exact-selection rubric must reconcile issuer, Euronext and IBKR contract identities.",
            "Execution gate still needs prospective executable quotes, depth, fills, commissions, and NAV-deviation evidence.",
            "Vehicle-specific Dutch tax and withholding treatment remains unresolved.",
        ],
        "gate_status": "ADVANCE_TO_EXACT_SELECTION_RUBRIC_WITH_CURRENCY_UNHEDGED_CAVEAT",
    }


def _review_mfeh(documents: Mapping[str, Mapping[str, Any]], prospectus_text: str) -> dict[str, Any]:
    product = documents["mfeh_product_page_issuer_html"]
    kid = documents["mfeh_kid_de_issuer_pdf"]
    factsheet = documents["mfeh_factsheet_en_issuer_pdf"]
    portfolio = documents["mfeh_portfolio_composition_issuer_pdf"]
    fund = _issuer_fund_object(product)
    kid_text = _pdf_text(kid)
    factsheet_text = _pdf_text(factsheet)
    if fund["currency_hedged"] != "1":
        raise ValueError("MFEH issuer currency_hedged flag expected 1")
    if not _contains(kid_text, "Wechselkursrisiko", "abgesichert"):
        raise ValueError("MFEH German KID hedge statement missing")
    return {
        "subject_id": "managed-futures-imgp-mfeh",
        "symbol": "MFEH",
        "isin": "LU3359622902",
        "standing": "unselected_due_diligence_subject",
        "documents_used": [
            _doc_used(documents, "mfeh_product_page_issuer_html"),
            _doc_used(documents, "mfeh_kid_de_issuer_pdf"),
            _doc_used(documents, "mfeh_factsheet_en_issuer_pdf"),
            _doc_used(documents, "mfeh_portfolio_composition_issuer_pdf"),
            _doc_used(documents, "mfeh_xetra_new_etfs_listing_html"),
            _doc_used(documents, "mfeh_deutsche_boerse_listing_html"),
            _doc_used(documents, "imgp_prospectus_en_sg_shared_pdf"),
        ],
        "identity": {
            "issuer_product_name": fund["sub_fund_name"],
            "share_class_name": fund["share_class_name"],
            "share_class_inception": fund["share_class_inception"],
            "share_currency": fund["currency"],
            "dividend_policy": fund["dividend_policy"],
            "legal_structure": fund["legal_structure"],
            "issuer_currency_hedged_flag": True,
            "bloomberg_code": fund["bloomberg_code"],
            "registered_locations": fund["registered_locations"],
        },
        "currency_and_hedge": {
            "fund_accounting_currency": "USD",
            "share_currency": fund["currency"],
            "share_class_hedge_indicator": "HP_PASSIVE_HEDGING_INDICATED_BY_SHARE_CLASS_NAME_AND_ISSUER_FLAG",
            "issuer_currency_hedged_flag": True,
            "prospectus_hp_definition_found": True,
            "conclusion": "MFEH appears to be the EUR passive-hedged share class, but the English KID is currently missing; hedge semantics remain blocked pending English KID or owner-approved translation review.",
        },
        "strategy_semantics": _common_strategy(prospectus_text, factsheet_text),
        "risk_semantics": _risk_from_kid(kid_text),
        "cost_semantics": _costs_from_sources(fund, kid_text, factsheet_text),
        "implementation_semantics": _implementation_semantics(
            factsheet_text,
            str(portfolio["sha256"]),
            "Deutsche Boerse/Xetra listing pages bound for LU3359622902 / MFEH",
        ),
        "blockers": [
            "Issuer-advertised English KID currently returns HTTP 404; German KID cannot silently substitute without a translation gate.",
            "Private history is extremely short and quote-bar spread diagnostics are currently wide.",
            "Exact-selection rubric must reconcile issuer, Deutsche Boerse/Xetra and IBKR contract identities.",
            "Execution gate still needs prospective executable quotes, depth, fills, commissions, and NAV-deviation evidence.",
            "Vehicle-specific Dutch tax and withholding treatment remains unresolved.",
        ],
        "gate_status": "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW",
    }


def build_artifact() -> dict[str, Any]:
    intake = _load_json(RANK3_INTAKE_PATH)
    binding = _load_json(DOCUMENT_BINDING_PATH)
    if intake["queue_selection"]["selected_rank3_research_lane"] != "d5_funded_managed_futures_successor:v1":
        raise ValueError("Rank 3 intake no longer points to managed futures")
    if binding["status"] != "official_document_binding_installed_with_mfeh_english_kid_blocker_no_product_selection":
        raise ValueError("document binding status unexpected")
    documents = _bound_documents(binding)
    prospectus_text = _pdf_text(documents["imgp_prospectus_en_sg_shared_pdf"])
    if not _contains(prospectus_text, "Accounting currency of the Fund: USD", "iMGP DBi Managed Futures Fund"):
        raise ValueError("shared prospectus DBi/USD semantic checks failed")
    if not _contains(prospectus_text, "Passive hedging", "HP"):
        raise ValueError("shared prospectus HP definition not found")
    dbmfe = _review_dbmfe(documents, prospectus_text)
    mfeh = _review_mfeh(documents, prospectus_text)
    portfolio_hash_same = (
        documents["dbmfe_portfolio_composition_issuer_pdf"]["sha256"]
        == documents["mfeh_portfolio_composition_issuer_pdf"]["sha256"]
    )
    generated_at = datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds")
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": generated_at,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "rank3_managed_futures_intake": _file_reference(
                RANK3_INTAKE_PATH,
                "Rank 3 managed-futures intake receipt",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "hash-bound current official issuer and exchange document receipt",
            ),
        },
        "extraction_controls": {
            "pdf_extraction_engine": "pdfplumber text extraction over hash-verified private official PDF bytes",
            "html_extraction_method": "issuer product-page JSON object parsed for static non-performance fields only",
            "document_hashes_verified": True,
            "performance_tables_extracted": False,
            "raw_text_published": False,
            "review_boundary": "identity, share-class, currency, hedge, risk, cost, strategy and implementation semantics only",
        },
        "subject_semantic_reviews": [dbmfe, mfeh],
        "cross_subject_findings": {
            "same_sub_fund": True,
            "same_strategy_semantics": True,
            "same_portfolio_composition_hash": portfolio_hash_same,
            "key_difference": "DBMFE is the unhedged EUR share class; MFEH is indicated as EUR HP/passive hedged but blocked by missing English KID.",
            "cost_model_implication": "Use 0.75% ongoing-cost evidence for managed-futures due diligence; do not rank after tax or double-count costs already in adjusted prices.",
            "selection_implication": "DBMFE can enter a non-return exact-selection rubric with an unhedged-currency caveat; MFEH remains document-blocked until English KID or translation gate resolves.",
        },
        "interpretation": {
            "result_label": "SEMANTIC_REVIEW_ONLY_NOT_PRODUCT_SELECTION",
            "dbmfe_gate_status": "ADVANCE_TO_EXACT_SELECTION_RUBRIC_WITH_CURRENCY_UNHEDGED_CAVEAT",
            "mfeh_gate_status": "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "Both subjects are the same iMGP DBi Managed Futures Fund strategy: UCITS, active, long/short across major asset classes using futures/forwards and a Dynamic Beta Engine process.",
                "DBMFE has cleaner English-document availability but is not currency hedged; EUR share/trading currency should not be confused with hedging against the USD accounting currency.",
                "MFEH appears economically cleaner for EUR hedge intent, but remains blocked because its English KID is currently missing and its market-data/spread evidence is weaker.",
                "The review supports a next rubric gate; it does not admit a product or authorize any capital.",
            ],
            "remaining_blockers": [
                "Resolve MFEH English KID or approve a controlled translation review from the bound German KID.",
                "Build the exact-selection rubric with hard currency, document, venue, tax, fee, liquidity and execution thresholds.",
                "Reconcile issuer/exchange identities with IBKR read-only contract details and histories.",
                "Complete prospective executable quote/depth/fill/NAV-deviation evidence before any learning pilot.",
                "Confirm Dutch tax and withholding treatment before after-tax ranking.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "document_hashes_verified_against_binding": True,
            "performance_tables_extracted": False,
            "raw_document_text_published": False,
            "dbmfe_currency_unhedged_caveat_recorded": True,
            "mfeh_english_kid_blocker_preserved": True,
            "both_subjects_remain_unselected": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Create the Rank 3 exact-selection rubric with explicit pass/defer/fail rules before any return comparison.",
            "Apply the rubric to DBMFE and MFEH using the current document, IBKR, cost, tax, currency and execution evidence.",
            "If one subject survives, seal benchmark/funding/cost rules and prepare a forward ledger preregistration.",
            "If neither subject survives, return funded managed futures to the candidate shelf with documented blockers.",
        ],
    }
    issues = policy.validate_semantic_review(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    reviews = {item["subject_id"]: item for item in payload["subject_semantic_reviews"]}
    dbmfe = reviews["managed-futures-imgp-r-eur"]
    mfeh = reviews["managed-futures-imgp-mfeh"]
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Semantic Review",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "The hash-bound issuer documents support semantic due diligence for the "
            "managed-futures lane, but still do not select a product or admit a sleeve."
        ),
        "",
        f"- DBMFE gate: {dbmfe['gate_status']}",
        f"- MFEH gate: {mfeh['gate_status']}",
        f"- Shared risk indicator: {dbmfe['risk_semantics']['summary_risk_indicator_1_to_7']}/7",
        f"- Recommended holding period: {dbmfe['risk_semantics']['recommended_holding_years']} years",
        f"- KID ongoing-cost evidence: {dbmfe['cost_semantics']['ongoing_costs_kid_percent']:.2f}%",
        f"- KID transaction-cost evidence: {dbmfe['cost_semantics']['transaction_costs_kid_percent']:.2f}%",
        "",
        "## Interpretation",
        "",
        (
            "DBMFE has better English document availability and can move into an exact-selection "
            "rubric, but only with an explicit unhedged-currency caveat. MFEH appears to be the "
            "EUR passive-hedged class, yet remains blocked until the English KID resolves or a "
            "translation-review gate is approved."
        ),
        "",
        "## Boundary",
        "",
        (
            "No performance tables were extracted or used. No product is selected, no candidate is "
            "admitted, and no allocation, order, or trade authority exists."
        ),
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
    print(json.dumps(policy.summarize_semantic_review(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
