"""Build the V22 Rank 3 managed-futures official document-binding receipt."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_managed_futures_document_binding as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
PRIVATE_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/official-documents/"
    / "v22-rank3-managed-futures-v1-2026-08-20"
)
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.md"

RANK3_INTAKE_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
DECLARATION_PATH = DOCS_ROOT / "d5-successor-candidate-funded-managed-futures-v1-2026-08-14.json"
DISPOSITION_PATH = DOCS_ROOT / "d5-successor-product-feasibility-disposition-v1-2026-08-15.md"

FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; InvestCopilotResearchBot/1.0)",
    "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.8",
    "Accept-Encoding": "identity",
}
TIMEOUT_SECONDS = 45


@dataclass(frozen=True)
class Target:
    document_id: str
    subject_ids: tuple[str, ...]
    role: str
    source_type: str
    source_priority: str
    url: str
    filename: str
    required_for_gate: bool
    gate_relevance: str
    notes: str
    expected_statuses: tuple[int, ...] = (200,)


TARGETS = (
    Target(
        document_id="imgp_managed_futures_fund_landing_page",
        subject_ids=("managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"),
        role="issuer shared fund landing page",
        source_type="issuer",
        source_priority="primary",
        url="https://www.imgp.com/imgp-dbi-managed-futures-fund/",
        filename="imgp-managed-futures-fund-landing-page.html",
        required_for_gate=True,
        gate_relevance="confirms the issuer fund page exposes both DBMFE and MFEH share-class entry points",
        notes="shared issuer HTML page; no economic text extracted into public receipt",
    ),
    Target(
        document_id="dbmfe_product_page_issuer_html",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE issuer product page",
        source_type="issuer",
        source_priority="primary",
        url="https://www.imgp.com/fund/LU2951555403/",
        filename="dbmfe-issuer-product-page.html",
        required_for_gate=True,
        gate_relevance="binds current issuer product page before KID/prospectus semantic review",
        notes="issuer HTML page for LU2951555403",
    ),
    Target(
        document_id="dbmfe_factsheet_en_issuer_pdf",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE English factsheet",
        source_type="issuer",
        source_priority="primary",
        url="https://www.imgp.com/uploads/factsheets/LU2951555403_FACTSHEETS_EN.pdf",
        filename="dbmfe-factsheet-en.pdf",
        required_for_gate=True,
        gate_relevance="supports fee, class, listing and descriptive field reconciliation",
        notes="factsheet is supporting evidence only, not a performance claim admission",
    ),
    Target(
        document_id="dbmfe_kid_en_issuer_pdf",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE English PRIIP KID",
        source_type="issuer",
        source_priority="primary",
        url=(
            "https://extranet.imgp.com/api/attachments/preview/"
            "KIDDOC-2026-02-12-EN-00-2026-02-12-LU2951555403-"
            "iMGP_DBi_Managed_Futures_Fund_R_EUR_UCITS_ETF.pdf"
        ),
        filename="dbmfe-priip-kid-en.pdf",
        required_for_gate=True,
        gate_relevance="required for DBMFE risk, cost, class and investor-document review",
        notes="bound as English legal disclosure evidence",
    ),
    Target(
        document_id="dbmfe_kid_nl_issuer_pdf",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE Dutch PRIIP KID",
        source_type="issuer",
        source_priority="primary",
        url=(
            "https://extranet.imgp.com/api/attachments/preview/"
            "KIDDOC-2026-02-12-NL-00-2026-06-12-LU2951555403-"
            "iMGP_DBi_Managed_Futures_Fund_R_EUR_UCITS_ETF.pdf"
        ),
        filename="dbmfe-priip-kid-nl.pdf",
        required_for_gate=False,
        gate_relevance="supports Netherlands-facing document comparison after English review",
        notes="secondary language KID for local investor context",
    ),
    Target(
        document_id="dbmfe_portfolio_composition_issuer_pdf",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE portfolio composition",
        source_type="issuer",
        source_priority="primary",
        url="https://extranet.imgp.com/api/attachments/preview/Portfolio_Composition-2026-06-30-EN-00-LU2951555403.pdf",
        filename="dbmfe-portfolio-composition-2026-06-30-en.pdf",
        required_for_gate=True,
        gate_relevance="supports exposure, derivative and cash-collateral semantic review",
        notes="position-level document bytes archived privately; public receipt does not extract holdings",
    ),
    Target(
        document_id="dbmfe_euronext_listing_html",
        subject_ids=("managed-futures-imgp-r-eur",),
        role="DBMFE Euronext listing page",
        source_type="exchange",
        source_priority="primary",
        url="https://live.euronext.com/en/product/etfs/LU2951555403-XPAR",
        filename="dbmfe-euronext-listing.html",
        required_for_gate=True,
        gate_relevance="supports listing venue and exchange identity reconciliation",
        notes="exchange page bytes only; no exchange price fields promoted here",
    ),
    Target(
        document_id="mfeh_product_page_issuer_html",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH issuer product page",
        source_type="issuer",
        source_priority="primary",
        url="https://www.imgp.com/fund/LU3359622902/",
        filename="mfeh-issuer-product-page.html",
        required_for_gate=True,
        gate_relevance="binds current issuer product page before KID/prospectus semantic review",
        notes="issuer HTML page for LU3359622902; page advertises English KID link that currently returns 404",
    ),
    Target(
        document_id="mfeh_factsheet_en_issuer_pdf",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH English factsheet",
        source_type="issuer",
        source_priority="primary",
        url="https://www.imgp.com/uploads/factsheets/LU3359622902_FACTSHEETS_EN.pdf",
        filename="mfeh-factsheet-en.pdf",
        required_for_gate=True,
        gate_relevance="supports fee, hedge, class, listing and descriptive field reconciliation",
        notes="factsheet is supporting evidence only, not a performance claim admission",
    ),
    Target(
        document_id="mfeh_kid_en_issuer_advertised_current_404",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH English PRIIP KID issuer-advertised URL",
        source_type="issuer",
        source_priority="primary",
        url=(
            "https://extranet.imgp.com/api/attachments/preview/"
            "KIDDOC-2026-04-29-EN-00-2026-04-29-LU3359622902-"
            "iMGP_DBi_Managed_Futures_Fund_R_EUR_HP_UCITS_ETF.pdf"
        ),
        filename="mfeh-priip-kid-en.pdf",
        required_for_gate=True,
        gate_relevance="required English disclosure review is blocked until this resolves or owner accepts a translation workflow",
        notes="current retrieval returns HTTP 404 even though the issuer product page advertises this URL",
        expected_statuses=(404,),
    ),
    Target(
        document_id="mfeh_kid_de_issuer_pdf",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH German PRIIP KID",
        source_type="issuer",
        source_priority="secondary",
        url=(
            "https://extranet.imgp.com/api/attachments/preview/"
            "KIDDOC-2026-04-29-DE-00-2026-04-29-LU3359622902-"
            "iMGP_DBi_Managed_Futures_Fund_R_EUR_HP_UCITS_ETF.pdf"
        ),
        filename="mfeh-priip-kid-de.pdf",
        required_for_gate=False,
        gate_relevance="proves current KID document continuity for a non-English official language",
        notes="alternate language KID is bound but does not by itself complete English semantic review",
    ),
    Target(
        document_id="mfeh_portfolio_composition_issuer_pdf",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH portfolio composition",
        source_type="issuer",
        source_priority="primary",
        url="https://extranet.imgp.com/api/attachments/preview/Portfolio_Composition-2026-06-30-EN-00-LU3359622902.pdf",
        filename="mfeh-portfolio-composition-2026-06-30-en.pdf",
        required_for_gate=True,
        gate_relevance="supports exposure, derivative and cash-collateral semantic review",
        notes="position-level document bytes archived privately; public receipt does not extract holdings",
    ),
    Target(
        document_id="mfeh_xetra_new_etfs_listing_html",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH Xetra new ETF listing page",
        source_type="exchange",
        source_priority="secondary",
        url="https://www.xetra.com/xetra-en/instruments/etfs-etps/statistics/new-etfs-etps",
        filename="mfeh-xetra-new-etfs-page.html",
        required_for_gate=True,
        gate_relevance="supports listing introduction and exchange identity reconciliation",
        notes="exchange page bytes only; no exchange price fields promoted here",
    ),
    Target(
        document_id="mfeh_deutsche_boerse_listing_html",
        subject_ids=("managed-futures-imgp-mfeh",),
        role="MFEH Deutsche Boerse listing page",
        source_type="exchange",
        source_priority="primary",
        url="https://live.deutsche-boerse.com/en/etf/imgp-dbi-managed-futures-fund-r-eur-hp-ucits-etf",
        filename="mfeh-deutsche-boerse-listing.html",
        required_for_gate=True,
        gate_relevance="supports exact exchange/listing venue reconciliation",
        notes="exchange page bytes only; no exchange price fields promoted here",
    ),
    Target(
        document_id="imgp_prospectus_en_sg_shared_pdf",
        subject_ids=("managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"),
        role="iMGP prospectus English/Singapore shared document",
        source_type="issuer",
        source_priority="primary",
        url="https://extranet.imgp.com/api/attachments/preview/iMGP_Prospectus_2026-02-18_EN-SG.pdf",
        filename="imgp-prospectus-2026-02-18-en-sg.pdf",
        required_for_gate=True,
        gate_relevance="shared prospectus required for both share classes before semantic product review",
        notes="bound once and referenced by both DBMFE and MFEH subjects",
    ),
)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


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


def _private_archive(path: Path, raw: bytes) -> dict[str, Any]:
    return {
        "path": str(path.relative_to(REPO_ROOT)),
        "mode": "0600",
        "bytes": len(raw),
        "sha256": _sha256(raw),
    }


def _fetch(target: Target, retrieved_at: str) -> dict[str, Any]:
    request = Request(target.url, headers=FETCH_HEADERS)
    final_url = target.url
    content_type: str | None = None
    with_status: int
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
            with_status = int(response.status)
            final_url = response.geturl()
            content_type = response.headers.get("content-type")
    except HTTPError as exc:
        with_status = int(exc.code)
        final_url = exc.url
        content_type = exc.headers.get("content-type") if exc.headers else None
        raw = b""
    if with_status not in target.expected_statuses:
        raise RuntimeError(f"{target.document_id} returned HTTP {with_status}; expected {target.expected_statuses}")
    status = "BOUND" if with_status == 200 else "MISSING_CURRENT_HTTP_404"
    archive: dict[str, Any] | None = None
    digest: str | None = None
    content_length = 0
    if status == "BOUND":
        if not raw:
            raise RuntimeError(f"{target.document_id} returned no bytes")
        digest = _sha256(raw)
        content_length = len(raw)
        PRIVATE_ROOT.mkdir(parents=True, exist_ok=True)
        os.chmod(PRIVATE_ROOT, 0o700)
        private_path = PRIVATE_ROOT / target.filename
        private_path.write_bytes(raw)
        os.chmod(private_path, 0o600)
        archive = _private_archive(private_path, raw)
    return {
        "document_id": target.document_id,
        "subject_ids": list(target.subject_ids),
        "role": target.role,
        "source_type": target.source_type,
        "source_priority": target.source_priority,
        "url": target.url,
        "final_url": final_url,
        "retrieval_method": "urllib.request with browser-like headers and Accept-Encoding: identity",
        "retrieved_at": retrieved_at,
        "http_status": with_status,
        "status": status,
        "content_type": content_type or "unavailable",
        "content_length_bytes": content_length,
        "sha256": digest,
        "private_archive": archive,
        "required_for_gate": target.required_for_gate,
        "gate_relevance": target.gate_relevance,
        "notes": target.notes,
    }


def _subject_summary(subject_id: str, bindings: list[Mapping[str, Any]]) -> dict[str, Any]:
    subject_records = [item for item in bindings if subject_id in item["subject_ids"]]
    required = [item for item in subject_records if item["required_for_gate"] is True]
    required_bound = [item for item in required if item["status"] == "BOUND"]
    english_kid = next((item for item in subject_records if "kid_en" in item["document_id"]), None)
    alternate_kid_bound = any(
        "kid_" in item["document_id"] and "kid_en" not in item["document_id"] and item["status"] == "BOUND"
        for item in subject_records
    )
    if subject_id == "managed-futures-imgp-mfeh":
        gate = "BLOCKED_PENDING_ENGLISH_KID_OR_OWNER_APPROVED_TRANSLATION_REVIEW"
    else:
        gate = "DOCUMENTS_BOUND_READY_FOR_SEMANTIC_REVIEW_NOT_SELECTION"
    return {
        "subject_id": subject_id,
        "required_document_targets": len(required),
        "required_document_targets_bound": len(required_bound),
        "english_kid_status": english_kid["status"] if english_kid else "NOT_TARGETED",
        "alternate_non_english_kid_bound": alternate_kid_bound,
        "document_gate_status": gate,
    }


def _status_summary(bindings: list[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "total_document_targets": len(bindings),
        "bound_document_count": sum(1 for item in bindings if item["status"] == "BOUND"),
        "missing_current_http_error_count": sum(1 for item in bindings if item["status"] == "MISSING_CURRENT_HTTP_404"),
        "required_for_gate_count": sum(1 for item in bindings if item["required_for_gate"] is True),
        "required_for_gate_bound_count": sum(
            1 for item in bindings if item["required_for_gate"] is True and item["status"] == "BOUND"
        ),
        "subjects": [
            _subject_summary("managed-futures-imgp-r-eur", bindings),
            _subject_summary("managed-futures-imgp-mfeh", bindings),
        ],
    }


def build_artifact() -> dict[str, Any]:
    intake = _load_json(RANK3_INTAKE_PATH)
    declaration = _load_json(DECLARATION_PATH)
    if intake["queue_selection"]["selected_rank3_research_lane"] != "d5_funded_managed_futures_successor:v1":
        raise ValueError("Rank 3 intake no longer points to managed futures")
    if declaration["candidate_id"] != "d5_funded_managed_futures_successor:v1":
        raise ValueError("managed-futures declaration identity mismatch")
    retrieved_at = datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds")
    bindings = [_fetch(target, retrieved_at) for target in TARGETS]
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": retrieved_at,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "rank3_managed_futures_intake": _file_reference(
                RANK3_INTAKE_PATH,
                "Rank 3 managed-futures intake receipt that requires official document binding next",
            ),
            "funded_managed_futures_declaration": _file_reference(
                DECLARATION_PATH,
                "declared D5 funded managed-futures successor research candidate",
            ),
            "d5_product_feasibility_disposition": _file_reference(
                DISPOSITION_PATH,
                "product-class feasibility disposition advancing managed futures to exact-selection due diligence",
            ),
        },
        "source_universe": {
            "subjects": [
                {
                    "subject_id": "managed-futures-imgp-r-eur",
                    "isin": "LU2951555403",
                    "symbol": "DBMFE",
                    "con_id": 772758995,
                    "currency": "EUR",
                    "primary_exchange": "SBF",
                    "standing": "unselected_due_diligence_subject",
                },
                {
                    "subject_id": "managed-futures-imgp-mfeh",
                    "isin": "LU3359622902",
                    "symbol": "MFEH",
                    "con_id": 884715186,
                    "currency": "EUR",
                    "primary_exchange": "IBIS2",
                    "standing": "unselected_due_diligence_subject",
                },
            ],
            "official_source_types": ["issuer", "exchange"],
            "document_target_count": len(TARGETS),
            "retrieval_boundary": (
                "current official issuer and exchange bytes only; no document text, holdings, returns, "
                "or performance values are extracted into the public receipt"
            ),
        },
        "document_bindings": bindings,
        "status_summary": _status_summary(bindings),
        "interpretation": {
            "result_label": "OFFICIAL_DOCUMENT_BINDING_ONLY_NOT_PRODUCT_SELECTION",
            "research_lane_advanced": "d5_funded_managed_futures_successor:v1",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE now has issuer product page, English KID, Dutch KID, factsheet, portfolio composition, shared prospectus, and Euronext listing bytes hash-bound for semantic review.",
                "MFEH now has issuer product page, English factsheet, German KID, portfolio composition, shared prospectus, Xetra listing context, and Deutsche Boerse listing bytes hash-bound.",
                "MFEH's issuer-advertised English KID URL currently returns HTTP 404, so MFEH cannot pass the document gate until that resolves or the owner approves a translation-review workflow.",
                "No document byte binding is treated as return evidence, product selection, sleeve admission, or capital authority.",
            ],
            "remaining_blockers": [
                "Resolve MFEH English KID availability or explicitly approve a controlled translation review from a bound official non-English KID.",
                "Parse bound KID, prospectus and factsheet bytes for share-class, currency, hedging, cost, risk and derivative-use semantics.",
                "Reconcile issuer and exchange listing identities against IBKR read-only contract details before exact product selection.",
                "Complete vehicle-specific tax, withholding, spread/depth/fill and NAV-deviation due diligence.",
                "Only after exact product, benchmark, costs, tax, currency and funding rule are sealed, build the forward ledger preregistration.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "current_official_retrieval_attempted": True,
            "successful_raw_bytes_archived_private": True,
            "public_receipt_contains_raw_document_text": False,
            "public_receipt_contains_raw_ibkr_rows": False,
            "mfeh_english_kid_404_recorded": True,
            "dbmfe_core_issuer_documents_bound": True,
            "mfeh_alternate_non_english_kid_bound": True,
            "both_subjects_remain_unselected": True,
            "no_semantic_product_selection_made": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Run a semantic KID/prospectus/factsheet review over the bound official bytes for DBMFE.",
            "Resolve the MFEH English KID blocker or prepare an owner-approved translation-review gate using the bound German KID.",
            "Compare issuer and exchange identities to IBKR read-only contract details and flag any symbol, venue or class mismatches.",
            "Build a Rank 3 exact-selection rubric that can eliminate, retain, or defer each subject without looking at product return outcomes.",
        ],
    }
    issues = policy.validate_document_binding(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    summary = payload["status_summary"]
    subject_summaries = {item["subject_id"]: item for item in summary["subjects"]}
    dbmfe = subject_summaries["managed-futures-imgp-r-eur"]
    mfeh = subject_summaries["managed-futures-imgp-mfeh"]
    lines = [
        "# V22 Layer 1 Rank 3 Managed-Futures Official Document Binding",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "Current issuer and exchange documents have been retrieved and hash-bound for "
            "the managed-futures due-diligence lane. This is not an exact product "
            "selection, candidate admission, allocation, order, or trade authority."
        ),
        "",
        f"- Document targets: {summary['total_document_targets']}",
        f"- Bound documents: {summary['bound_document_count']}",
        f"- Current HTTP errors: {summary['missing_current_http_error_count']}",
        f"- Required-for-gate bound: {summary['required_for_gate_bound_count']} of {summary['required_for_gate_count']}",
        f"- DBMFE document gate: {dbmfe['document_gate_status']}",
        f"- MFEH document gate: {mfeh['document_gate_status']}",
        "",
        "## Key Finding",
        "",
        (
            "DBMFE has its core official document set bound and can proceed to semantic "
            "review. MFEH has an official German KID bound, but its issuer-advertised "
            "English KID URL currently returns HTTP 404, so it remains blocked until "
            "that document resolves or a controlled translation-review gate is approved."
        ),
        "",
        "## Boundary",
        "",
        (
            "The public receipt contains hashes, retrieval statuses and source URLs only. "
            "It does not publish raw document text, IBKR rows, return evidence, holdings "
            "detail, or performance claims. Both subjects remain unselected."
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
    print(json.dumps(policy.summarize_document_binding(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
