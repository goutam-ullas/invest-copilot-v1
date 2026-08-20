from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime
from typing import Any, Mapping
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import v22_layer1_rank3_managed_futures_tax_evidence_request as policy  # noqa: E402


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"

TAX_EVIDENCE_STATUS_PATH = DOCS_ROOT / "stage2-dutch-tax-evidence-status-2026-08-04.json"
TAX_MEASUREMENT_STATUS_PATH = DOCS_ROOT / "stage2-dutch-tax-measurement-status-2026-08-06.json"
TAX_OWNER_ACCEPTANCE_PATH = DOCS_ROOT / "stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json"
EXISTING_SPECIALIST_REQUEST_PATH = DOCS_ROOT / "dutch-tax-specialist-evidence-request-2026-08-05.md"
DOCUMENT_BINDING_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
)
SEMANTIC_REVIEW_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
)
CURRENCY_POLICY_MEMO_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
)

OUTPUT_JSON_PATH = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-tax-evidence-request-v1-2026-08-20.md"
)


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _subject_profile(subject: Mapping[str, Any]) -> dict[str, Any]:
    identity = subject["identity"]
    currency = subject["currency_and_hedge"]
    strategy = subject["strategy_semantics"]
    implementation = subject["implementation_semantics"]
    hedged = "hedged" if currency["issuer_currency_hedged_flag"] else "unhedged"
    return {
        "subject_id": subject["subject_id"],
        "isin": subject["isin"],
        "share_class_name": identity["share_class_name"],
        "legal_structure": identity["legal_structure"],
        "dividend_policy": identity["dividend_policy"],
        "share_currency": identity["share_currency"],
        "fund_accounting_currency": currency["fund_accounting_currency"],
        "currency_hedge_status": hedged,
        "strategy_vehicle_features": [
            "Luxembourg SICAV UCITS share class",
            "accumulating dividend policy",
            "funded managed-futures strategy using futures and forwards",
            "portfolio composition includes futures, structured products, US Treasury bills and futures margin",
            f"subscription/redemption liquidity recorded as {implementation['subscription_redemption_liquidity']}",
            f"settlement cycle recorded as {implementation['settlement_cycle']}",
            f"commodity exposure route recorded as: {strategy['commodity_exposure_route']}",
        ],
        "specific_tax_questions": [
            "Confirm whether this exact Luxembourg UCITS ETF share class is treated differently from ordinary accumulating UCITS ETFs for a Netherlands-tax-resident individual.",
            "Confirm whether embedded futures/forwards, structured products, Treasury bills or futures margin inside the fund create any owner-level tax treatment different from holding the fund share.",
            "Confirm whether the accumulating policy changes reporting, withholding, recoverability or owner-level taxable income recognition.",
            "Confirm whether EUR share currency, USD fund accounting currency, or the hedge/unhedged share-class status changes Dutch tax treatment or only economic measurement.",
        ],
    }


def build_artifact() -> dict[str, Any]:
    semantic = _load_json(SEMANTIC_REVIEW_PATH)
    subjects = [_subject_profile(item) for item in semantic["subject_semantic_reviews"]]
    subjects.sort(key=lambda item: item["subject_id"])
    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": dict(policy.AUTHORITY),
        "policy": dict(policy.POLICY),
        "input_references": {
            "stage2_dutch_tax_evidence_status": _file_reference(
                TAX_EVIDENCE_STATUS_PATH,
                "prior Dutch tax evidence status requiring specialist confirmation",
            ),
            "stage2_dutch_tax_measurement_status": _file_reference(
                TAX_MEASUREMENT_STATUS_PATH,
                "owner-accepted provisional Dutch tax measurement boundary",
            ),
            "stage2_dutch_tax_measurement_owner_acceptance": _file_reference(
                TAX_OWNER_ACCEPTANCE_PATH,
                "owner acceptance of provisional research measurement, not after-tax ranking",
            ),
            "existing_specialist_request": _file_reference(
                EXISTING_SPECIALIST_REQUEST_PATH,
                "general Dutch tax specialist evidence request",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "official DBMFE/MFEH issuer documents and legal evidence binding",
            ),
            "semantic_review": _file_reference(
                SEMANTIC_REVIEW_PATH,
                "managed-futures semantic review with vehicle fields",
            ),
            "currency_policy_decision_memo": _file_reference(
                CURRENCY_POLICY_MEMO_PATH,
                "DBMFE currency decision memo preserving no-selection status",
            ),
        },
        "tax_gate_status": {
            "specialist_confirmed": False,
            "qualified_tax_advice_claimed": False,
            "after_tax_candidate_ranking_authorized": False,
            "vehicle_specific_tax_admission_authorized": False,
            "allowed_until_confirmation": [
                "pre_tax_reporting",
                "clearly_labeled_provisional_after_tax_sensitivity",
                "vehicle_specific_tax_evidence_collection",
            ],
            "blocked_until_confirmation": [
                "after_tax_candidate_ranking",
                "withholding_tax_treatment_admission",
                "vehicle_specific_tax_admission",
                "tax_advice_claims",
            ],
        },
        "subject_tax_profiles": subjects,
        "specialist_evidence_request": {
            "request_purpose": (
                "Confirm Netherlands owner-level tax treatment for DBMFE and MFEH before "
                "any after-tax ranking, withholding treatment or vehicle-specific admission."
            ),
            "owner_and_account_scope": (
                "One Netherlands-tax-resident individual using an Interactive Brokers Ireland "
                "brokerage account, policy currency EUR, tax paid outside the mandate."
            ),
            "requested_effective_period": "2026 tax year and forward-looking modelling through the next annual refresh.",
            "required_response_metadata": [
                "specialist name, firm, professional capacity and contact details",
                "response date, effective tax year or period and source documents relied on",
                "account, owner and product scope",
                "which conclusions are advice versus modelling assumptions",
                "uncertainties or facts requiring annual refresh",
            ],
            "cross_vehicle_questions": [
                "Confirm Dutch classification of the IBKR Ireland account and whether Box 3 is the applicable framework for this owner and account.",
                "Confirm valuation date, asset/debt category, exemptions, partner assumptions and transition-law assumptions for 2026 and later modelling.",
                "Confirm whether accumulating UCITS ETF shares, distributing UCITS ETF shares, direct listed securities, physical ETCs and synthetic ETFs differ for owner-level tax treatment.",
                "Confirm whether transaction costs, bid-ask costs, FX conversion costs, fund expenses, financing costs or advisory costs affect the Dutch tax base or only economic return measurement.",
                "Confirm documentation needed to support actual after-tax reporting or future vehicle admission.",
            ],
            "managed_futures_specific_questions": [
                "Confirm treatment of a Luxembourg SICAV UCITS managed-futures ETF that holds futures, forwards, structured products, cash instruments, Treasury bills and futures margin inside the fund.",
                "Confirm whether the owner is taxed only on fund share value/distributions or whether underlying derivative/collateral activity creates any owner-level look-through issue.",
                "Confirm treatment and recoverability of withholding taxes or other embedded taxes inside the fund, if any.",
                "Confirm whether DBMFE unhedged EUR share class versus MFEH EUR-hedged share class changes tax treatment, reporting or only economic risk measurement.",
                "Confirm whether accumulating policy creates any reporting issue for taxable income, deemed returns, withholding, or fund-document retention.",
            ],
            "evidence_sources_to_consider": [
                "Dutch tax law and official Dutch tax authority guidance applicable to the effective period",
                "IBKR Ireland account facts supplied by the owner",
                "DBMFE and MFEH PRIIP KIDs, prospectus, issuer pages and portfolio-composition documents",
                "any treaty, fund domicile, withholding, or product-structure source the specialist considers material",
            ],
            "unacceptable_outputs": [
                "generic ETF tax comments not tied to the owner, account and exact products",
                "a zero-tax or no-withholding assumption without stated source and scope",
                "investment recommendation, product admission, allocation, order or trade instruction",
            ],
        },
        "interpretation": {
            "result_label": "TAX_EVIDENCE_REQUEST_ONLY_NOT_TAX_ADVICE_OR_SELECTION",
            "after_tax_candidate_ranking_made": False,
            "tax_advice_claimed": False,
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "The managed-futures tax blocker is now translated into exact specialist questions.",
                "The prior provisional Dutch tax measurement remains available only as labeled sensitivity.",
                "No after-tax ranking, withholding treatment or vehicle-specific tax admission is made.",
            ],
            "remaining_blockers": [
                "Authenticated specialist response for DBMFE and MFEH.",
                "Owner decision on DBMFE unhedged currency fit.",
                "Execution/NAV-deviation evidence sufficiency before any learning pilot.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "prior_tax_boundary_preserved": True,
            "subject_vehicle_fields_bound_to_semantic_review": True,
            "specialist_evidence_requested": True,
            "tax_advice_claimed": False,
            "after_tax_candidate_ranking_made": False,
            "vehicle_specific_tax_admission_authorized": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Send the specialist evidence request with DBMFE/MFEH product documents and owner/account scope.",
            "Keep managed-futures results pre-tax or clearly provisional until authenticated specialist evidence is received.",
            "After specialist response, build a separate tax-evidence review before any after-tax ranking or vehicle-specific admission.",
            "Keep exact selection, allocation, orders and trades closed.",
        ],
    }


def write_markdown(artifact: Mapping[str, Any], path: pathlib.Path) -> None:
    gate = artifact["tax_gate_status"]
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Tax Evidence Request",
        "",
        f"Generated: {artifact['generated_at']}",
        "",
        "## Gate Status",
        "",
        f"- Specialist confirmed: {gate['specialist_confirmed']}",
        f"- After-tax ranking authorized: {gate['after_tax_candidate_ranking_authorized']}",
        f"- Vehicle-specific tax admission authorized: {gate['vehicle_specific_tax_admission_authorized']}",
        "",
        "## Subjects",
        "",
    ]
    for subject in artifact["subject_tax_profiles"]:
        lines.append(
            f"- {subject['subject_id']} ({subject['isin']}): {subject['dividend_policy']}, "
            f"{subject['share_currency']} share currency, {subject['fund_accounting_currency']} accounting currency, "
            f"{subject['currency_hedge_status']}"
        )
    lines.extend([
        "",
        "## Request",
        "",
        artifact["specialist_evidence_request"]["request_purpose"],
        "",
        "## Boundary",
        "",
        "This is not tax advice and does not authorize after-tax ranking, product selection, vehicle admission, allocation, orders or trades.",
        "",
        "## Next Actions",
        "",
    ])
    lines.extend(f"- {item}" for item in artifact["next_actions"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build the V22 Rank 3 managed-futures tax evidence request"
    )
    parser.add_argument("--json-output", type=pathlib.Path, default=OUTPUT_JSON_PATH)
    parser.add_argument("--md-output", type=pathlib.Path, default=OUTPUT_MD_PATH)
    args = parser.parse_args()

    artifact = build_artifact()
    issues = policy.validate_tax_evidence_request(artifact)
    if issues:
        raise RuntimeError(f"invalid artifact: {issues}")
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_markdown(artifact, args.md_output)
    print(json.dumps(policy.summarize_tax_evidence_request(args.json_output), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
