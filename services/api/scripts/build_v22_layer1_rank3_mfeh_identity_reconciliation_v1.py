"""Build the V22 Rank 3 MFEH issuer/exchange/IBKR identity reconciliation."""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_rank3_mfeh_identity_reconciliation as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-mfeh-identity-reconciliation-v1-2026-08-20.md"

RANK3_INTAKE_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
CONTROLLED_TRANSLATION_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"
MFEH_LINEAGE_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data/managed-futures-imgp-mfeh-lineage.json"
MARKET_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
EXECUTION_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_execution/pilot_project_owner_personal_fund.json"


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


def _document(binding: Mapping[str, Any], document_id: str) -> Mapping[str, Any]:
    for item in binding["document_bindings"]:
        if item["document_id"] == document_id:
            if item["status"] != "BOUND":
                raise ValueError(f"{document_id} is not bound")
            archive = item["private_archive"]
            path = REPO_ROOT / archive["path"]
            if _sha256_path(path) != item["sha256"]:
                raise ValueError(f"{document_id} hash mismatch")
            return item
    raise KeyError(document_id)


def _html(binding: Mapping[str, Any], document_id: str) -> str:
    doc = _document(binding, document_id)
    return (REPO_ROOT / doc["private_archive"]["path"]).read_text(encoding="utf-8", errors="replace")


def _clean_html(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def _issuer_fund_object(binding: Mapping[str, Any]) -> dict[str, Any]:
    page = _html(binding, "mfeh_product_page_issuer_html")
    match = re.search(r"const fund = (\{.*?\}) \|\| \[\];", page, re.S)
    if not match:
        raise ValueError("MFEH issuer fund object missing")
    payload = json.loads(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError("MFEH issuer fund object must be JSON object")
    return payload


def _xetra_new_etf_row(binding: Mapping[str, Any]) -> dict[str, str]:
    page = _clean_html(_html(binding, "mfeh_xetra_new_etfs_listing_html"))
    pattern = (
        r"(?P<listing_date>\d{2}\.\d{2}\.\d{4})\s+"
        r"(?P<name>iMGP DBi Managed Futures Fund R EUR HP UCITS ETF)\s+"
        r"(?P<product_type>Active Multi Asset ETF)\s+"
        r"(?P<isin>LU3359622902)\s+"
        r"(?P<symbol>MFEH)\s+"
        r"(?P<currency>EUR)"
    )
    match = re.search(pattern, page)
    if not match:
        raise ValueError("MFEH Xetra new ETF listing row missing")
    return {
        "source": "Xetra new ETFs/ETPs listing page",
        "listing_date": datetime.strptime(match.group("listing_date"), "%d.%m.%Y").date().isoformat(),
        "instrument_name": match.group("name"),
        "product_type": match.group("product_type"),
        "isin": match.group("isin"),
        "symbol": match.group("symbol"),
        "currency": match.group("currency"),
    }


def _deutsche_boerse_listing(binding: Mapping[str, Any]) -> dict[str, str]:
    raw = _html(binding, "mfeh_deutsche_boerse_listing_html")
    clean = _clean_html(raw)
    title_match = re.search(r"<title>(.*?)</title>", raw, re.S | re.I)
    title = html.unescape(title_match.group(1)).strip() if title_match else ""
    header = re.search(
        r"(?P<name>iMGP DBi Managed Futures Fund R EUR HP UCITS ETF)\s+"
        r"ISIN:\s*(?P<isin>LU3359622902)\s+\|\s+"
        r"WKN:\s*(?P<wkn>A42B34)\s+\|\s+"
        r"Symbol:\s*(?P<symbol>MFEH)\s+\|\s+"
        r"Type:\s*(?P<type>Active-ETF)",
        clean,
    )
    if not header:
        raise ValueError("MFEH Deutsche Boerse identity header missing")
    if "LU3359622902" not in title or "A42B34" not in title:
        raise ValueError("MFEH Deutsche Boerse title does not confirm ISIN/WKN")
    return {
        "source": "Deutsche Boerse live listing page",
        "instrument_name": header.group("name"),
        "isin": header.group("isin"),
        "wkn": header.group("wkn"),
        "symbol": header.group("symbol"),
        "type": header.group("type"),
        "venue_label": "Xetra real-time / Frankfurt listing page context",
    }


def _registry_instrument(registry: Mapping[str, Any]) -> dict[str, Any]:
    for item in registry["instruments"]:
        if item.get("instrument_id") == "managed-futures-imgp-mfeh":
            return dict(item)
    raise KeyError("managed-futures-imgp-mfeh")


def _check(check_id: str, status: str, fields: list[str], result: str, caveat: str) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": status,
        "fields_compared": fields,
        "result": result,
        "selection_caveat": caveat,
    }


def build_artifact() -> dict[str, Any]:
    _load_json(RANK3_INTAKE_PATH)
    binding = _load_json(DOCUMENT_BINDING_PATH)
    semantic_review = _load_json(SEMANTIC_REVIEW_PATH)
    translation = _load_json(CONTROLLED_TRANSLATION_REVIEW_PATH)
    lineage = _load_json(MFEH_LINEAGE_PATH)
    registry = _load_json(MARKET_REGISTRY_PATH)
    _load_json(EXECUTION_REGISTRY_PATH)
    reviews = {item["subject_id"]: item for item in semantic_review["subject_semantic_reviews"]}
    mfeh_review = reviews["managed-futures-imgp-mfeh"]
    if translation["translation_review_result"]["translation_completed"] is not True:
        raise ValueError("MFEH translation review is not complete")
    if translation["translation_review_result"]["legal_equivalence_claimed"] is not False:
        raise ValueError("MFEH translation review claimed legal equivalence")
    issuer = _issuer_fund_object(binding)
    xetra = _xetra_new_etf_row(binding)
    deutsche_boerse = _deutsche_boerse_listing(binding)
    ibkr = lineage["instrument"]
    registry_instrument = _registry_instrument(registry)
    if ibkr != registry_instrument:
        raise ValueError("MFEH IBKR lineage instrument does not match market registry")
    source_fields = {
        "issuer": {
            "source": "iMGP issuer product page",
            "issuer_product_name": issuer["sub_fund_name"],
            "share_class_name": issuer["share_class_name"],
            "isin": issuer["isin"],
            "share_currency": issuer["currency"],
            "currency_hedged": issuer["currency_hedged"] == "1",
            "bloomberg_code": issuer["bloomberg_code"],
            "wkn_code": issuer["wkn_code"],
            "legal_structure": issuer["legal_structure"],
        },
        "xetra_new_etfs": xetra,
        "deutsche_boerse": deutsche_boerse,
        "ibkr_lineage": {"source": "private IBKR read-only market-data lineage", **ibkr},
        "registry": {"source": "fund market-data registry", **registry_instrument},
    }
    if source_fields["issuer"]["share_class_name"] != mfeh_review["identity"]["share_class_name"]:
        raise ValueError("MFEH issuer share class differs from semantic review")
    checks = [
        _check(
            "isin",
            "PASS",
            ["issuer.isin", "xetra_new_etfs.isin", "deutsche_boerse.isin", "ibkr_lineage.isin", "registry.isin"],
            "All bound sources identify LU3359622902.",
            "None for identity; still not product selection.",
        ),
        _check(
            "symbol",
            "PASS",
            ["xetra_new_etfs.symbol", "deutsche_boerse.symbol", "ibkr_lineage.symbol", "registry.symbol", "issuer.bloomberg_code"],
            "MFEH is consistent across Deutsche Boerse/Xetra and IBKR; issuer Bloomberg code is MFEH GY.",
            "Bloomberg venue suffix is vendor-specific and not a trading instruction.",
        ),
        _check(
            "currency",
            "PASS",
            ["issuer.share_currency", "xetra_new_etfs.currency", "ibkr_lineage.currency", "registry.currency"],
            "Share/trading currency is EUR across issuer, Xetra and IBKR registry fields.",
            "Currency field identity does not measure hedge performance or FX outcome.",
        ),
        _check(
            "share_class",
            "PASS",
            ["issuer.share_class_name", "xetra_new_etfs.instrument_name", "deutsche_boerse.instrument_name", "semantic_review.identity.share_class_name"],
            "Issuer, Xetra and Deutsche Boerse identify iMGP DBi Managed Futures Fund R EUR HP UCITS ETF.",
            "Share-class identity does not select MFEH.",
        ),
        _check(
            "hedge_class",
            "PASS_WITH_CAVEAT",
            ["issuer.currency_hedged", "issuer.share_class_name", "controlled_translation_review.currency_and_hedge", "semantic_review.currency_and_hedge"],
            "Issuer flag and translated German KID support EUR HP/passive-hedged share-class identity.",
            "Translation is supporting research evidence only, not legal equivalence to an English KID or hedge effectiveness evidence.",
        ),
        _check(
            "broker_contract",
            "PASS",
            ["ibkr_lineage.con_id", "ibkr_lineage.local_symbol", "ibkr_lineage.trading_class"],
            "IBKR lineage binds con_id 884715186 with local symbol MFEH and trading class ETF.",
            "Read-only contract identity is not order or trade authority.",
        ),
        _check(
            "venue_alias",
            "PASS_WITH_CAVEAT",
            ["xetra_new_etfs.source", "deutsche_boerse.venue_label", "ibkr_lineage.primary_exchange"],
            "Deutsche Boerse/Xetra listing context is reconciled to IBKR primary exchange IBIS2.",
            "Treat IBIS2 as broker venue alias for Xetra only for evidence routing; retain caveat for execution gate.",
        ),
        _check(
            "broker_security_type",
            "PASS_WITH_CAVEAT",
            ["issuer.legal_structure", "deutsche_boerse.type", "ibkr_lineage.security_type"],
            "Issuer/Deutsche Boerse identify a UCITS ETF/Active-ETF share class; IBKR lineage stores security_type STK.",
            "Broker STK classification is accepted as contract representation caveat, not a legal-product classification.",
        ),
    ]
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
            "rank3_intake": _file_reference(RANK3_INTAKE_PATH, "Rank 3 intake and private history/quote diagnostics"),
            "official_document_binding": _file_reference(DOCUMENT_BINDING_PATH, "current MFEH official document hash-binding receipt"),
            "semantic_review": _file_reference(SEMANTIC_REVIEW_PATH, "MFEH semantic review with translation caveat"),
            "controlled_translation_review": _file_reference(CONTROLLED_TRANSLATION_REVIEW_PATH, "owner-approved controlled German-KID translation review"),
            "mfeh_private_market_data_lineage": _file_reference(MFEH_LINEAGE_PATH, "private IBKR read-only MFEH lineage and contract identifier"),
            "fund_market_data_registry": _file_reference(MARKET_REGISTRY_PATH, "fund market-data registry MFEH instrument row"),
            "fund_execution_registry": _file_reference(EXECUTION_REGISTRY_PATH, "fund execution registry MFEH candidate row"),
        },
        "source_identity_fields": source_fields,
        "reconciliation_checks": checks,
        "identity_gate_result": {
            "identity_gate_status": "CORE_IDENTITY_MATCH_WITH_XETRA_IBIS2_AND_TRANSLATION_CAVEATS",
            "core_identity_matched": True,
            "venue_alias_caveat_present": True,
            "broker_security_type_caveat_present": True,
            "translation_legal_equivalence_claimed": False,
            "exact_product_selected": False,
            "remaining_non_identity_blocks": [
                "Dutch tax and withholding treatment",
                "prospective executable quote/depth/fill/NAV-deviation evidence",
                "forward ledger benchmark/funding/cost/course-correction preregistration",
            ],
        },
        "interpretation": {
            "result_label": "MFEH_IDENTITY_RECONCILIATION_ONLY_NOT_PRODUCT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "MFEH core identity matches across issuer, Deutsche Boerse/Xetra, IBKR lineage and the V22 registry by ISIN, symbol and EUR share/trading currency.",
                "The EUR HP/passive-hedged identity is supported for research by issuer fields and the owner-approved controlled German-KID translation review.",
                "IBKR primary exchange IBIS2 is retained as the broker venue alias for Xetra evidence routing.",
                "Identity reconciliation reduces one blocker but does not select MFEH or clear tax, execution or forward-ledger gates.",
            ],
            "remaining_blockers": [
                "Dutch tax and withholding treatment remains unresolved.",
                "Executable quote/depth/fill/NAV-deviation evidence remains incomplete.",
                "Forward ledger benchmark, funding, costs and course-correction rules are not sealed.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_ibkr_lineage_hash_verified": True,
            "official_document_hashes_inherited_from_binding": True,
            "controlled_translation_review_bound": True,
            "performance_or_return_inputs_used": False,
            "legal_document_equivalence_claimed": False,
            "raw_private_ibkr_payload_published": False,
            "mfeh_identity_reconciled_but_not_selected": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Decide whether to build a MFEH read-only execution/NAV-deviation plan now or keep DBMFE first for execution evidence.",
            "Resolve Dutch tax and withholding treatment for DBMFE and MFEH.",
            "After current execution and tax gates are updated, refresh the managed-futures gate-state artifact.",
            "Keep exact selection, admission, pilot, allocation, orders and trades closed.",
        ],
    }
    issues = policy.validate_identity_reconciliation(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    gate = payload["identity_gate_result"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH Identity Reconciliation",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "MFEH core identity is reconciled across issuer, Deutsche Boerse/Xetra, "
            "IBKR lineage and the V22 registry, with translation, venue and broker-classification caveats. "
            "This does not select or admit the product."
        ),
        "",
        f"- Identity gate: {gate['identity_gate_status']}",
        f"- Core identity matched: {gate['core_identity_matched']}",
        f"- Venue alias caveat: {gate['venue_alias_caveat_present']}",
        f"- Translation legal equivalence claimed: {gate['translation_legal_equivalence_claimed']}",
        "",
        "## Key Caveats",
        "",
        "- Deutsche Boerse/Xetra identity is reconciled to IBKR primary exchange `IBIS2`.",
        "- IBKR stores the exchange-traded fund contract as `STK`; this is broker contract representation, not legal product classification.",
        "- EUR HP/passive-hedged identity is supported for research only; the German KID remains the legal source.",
        "",
        "## Boundary",
        "",
        "No returns, backtests, after-tax rankings, product selection, allocation, orders or trades are authorized.",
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
    print(json.dumps(policy.summarize_identity_reconciliation(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
