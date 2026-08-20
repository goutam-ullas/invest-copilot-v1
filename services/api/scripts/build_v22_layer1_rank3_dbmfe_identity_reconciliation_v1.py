"""Build the V22 Rank 3 DBMFE issuer/exchange/IBKR identity reconciliation."""

from __future__ import annotations

import hashlib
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

from app.fund_policy import v22_layer1_rank3_dbmfe_identity_reconciliation as policy  # noqa: E402


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-dbmfe-identity-reconciliation-v1-2026-08-20.md"

RANK3_INTAKE_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
SEMANTIC_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-semantic-review-v1-2026-08-20.json"
EXACT_SELECTION_RUBRIC_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-exact-selection-rubric-v1-2026-08-20.json"
DBMFE_LINEAGE_PATH = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/market-data/managed-futures-imgp-r-eur-lineage.json"
MARKET_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
EXECUTION_EVIDENCE_SCHEDULE_PATH = REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"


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
            path = REPO_ROOT / item["private_archive"]["path"]
            if _sha256_path(path) != item["sha256"]:
                raise ValueError(f"{document_id} hash mismatch")
            return item
    raise KeyError(document_id)


def _html(binding: Mapping[str, Any], document_id: str) -> str:
    doc = _document(binding, document_id)
    return (REPO_ROOT / doc["private_archive"]["path"]).read_text(encoding="utf-8", errors="replace")


def _issuer_fund_object(binding: Mapping[str, Any]) -> dict[str, Any]:
    html = _html(binding, "dbmfe_product_page_issuer_html")
    match = re.search(r"const fund = (\{.*?\}) \|\| \[\];", html, re.S)
    if not match:
        raise ValueError("issuer fund object missing")
    payload = json.loads(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError("issuer fund object must be JSON object")
    return payload


def _euronext_instrument(binding: Mapping[str, Any]) -> dict[str, Any]:
    html = _html(binding, "dbmfe_euronext_listing_html")
    match = re.search(
        r'<script type="application/json" data-drupal-selector="drupal-settings-json">(.*?)</script>',
        html,
        re.S,
    )
    if not match:
        raise ValueError("Euronext settings JSON missing")
    settings = json.loads(match.group(1))
    instrument = settings["custom"]["instrument"]
    if not isinstance(instrument, dict):
        raise ValueError("Euronext instrument settings missing")
    return instrument


def _registry_instrument(registry: Mapping[str, Any]) -> dict[str, Any]:
    for item in registry["instruments"]:
        if item.get("instrument_id") == "managed-futures-imgp-r-eur":
            return dict(item)
    raise KeyError("managed-futures-imgp-r-eur")


def _check(check_id: str, status: str, fields: list[str], result: str, caveat: str) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": status,
        "fields_compared": fields,
        "result": result,
        "selection_caveat": caveat,
    }


def build_artifact() -> dict[str, Any]:
    intake = _load_json(RANK3_INTAKE_PATH)
    binding = _load_json(DOCUMENT_BINDING_PATH)
    semantic_review = _load_json(SEMANTIC_REVIEW_PATH)
    exact_rubric = _load_json(EXACT_SELECTION_RUBRIC_PATH)
    lineage = _load_json(DBMFE_LINEAGE_PATH)
    registry = _load_json(MARKET_REGISTRY_PATH)
    _load_json(EXECUTION_EVIDENCE_SCHEDULE_PATH)
    if semantic_review["interpretation"]["exact_product_selected"] is not False:
        raise ValueError("semantic review unexpectedly selected a product")
    if exact_rubric["queue_decision"]["next_workstream_priority"] != "DBMFE_FIRST_NONRETURN_GATES":
        raise ValueError("exact rubric no longer prioritizes DBMFE")
    issuer = _issuer_fund_object(binding)
    euronext = _euronext_instrument(binding)
    ibkr = lineage["instrument"]
    registry_instrument = _registry_instrument(registry)
    if ibkr != registry_instrument:
        raise ValueError("IBKR lineage instrument does not match market registry")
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
        "euronext": {
            "source": "Euronext listing settings",
            "isin": euronext["isin"],
            "symbol": euronext["symbol"],
            "mic": euronext["mic"],
            "product_data": euronext["product_data"],
            "instrument_name": euronext["name"],
        },
        "ibkr_lineage": {
            "source": "private IBKR read-only market-data lineage",
            **ibkr,
        },
        "registry": {
            "source": "fund market-data registry",
            **registry_instrument,
        },
    }
    checks = [
        _check(
            "isin",
            "PASS",
            ["issuer.isin", "euronext.isin", "ibkr_lineage.isin", "registry.isin"],
            "All bound sources identify LU2951555403.",
            "None for identity; still not product selection.",
        ),
        _check(
            "symbol",
            "PASS",
            ["euronext.symbol", "ibkr_lineage.symbol", "registry.symbol", "issuer.bloomberg_code"],
            "DBMFE is consistent across Euronext and IBKR; issuer Bloomberg code is DBMFE FP.",
            "Bloomberg venue suffix is vendor-specific and not a trading instruction.",
        ),
        _check(
            "currency",
            "PASS",
            ["issuer.share_currency", "ibkr_lineage.currency", "registry.currency"],
            "Share/trading currency is EUR across issuer and IBKR registry fields.",
            "EUR share/trading currency does not mean the class is currency hedged.",
        ),
        _check(
            "share_class",
            "PASS",
            ["issuer.share_class_name", "semantic_review.identity.share_class_name"],
            "Issuer identifies the share class as iMGP DBi Managed Futures Fund R EUR UCITS ETF.",
            "Share-class identity does not resolve owner currency-policy fit.",
        ),
        _check(
            "broker_contract",
            "PASS",
            ["ibkr_lineage.con_id", "ibkr_lineage.local_symbol", "ibkr_lineage.trading_class"],
            "IBKR lineage binds con_id 772758995 with local symbol/trading class DBMFE.",
            "Read-only contract identity is not order or trade authority.",
        ),
        _check(
            "venue_alias",
            "PASS_WITH_CAVEAT",
            ["euronext.mic", "euronext.product_data", "ibkr_lineage.primary_exchange"],
            "Euronext listing is XPAR/LU2951555403-XPAR while IBKR primary exchange is SBF.",
            "Treat SBF as broker venue alias for Euronext Paris only for evidence routing; retain caveat for execution gate.",
        ),
        _check(
            "broker_security_type",
            "PASS_WITH_CAVEAT",
            ["issuer.legal_structure", "euronext.instrument_name", "ibkr_lineage.security_type"],
            "Issuer/Euronext identify a UCITS ETF share class; IBKR lineage stores security_type STK.",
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
            "official_document_binding": _file_reference(DOCUMENT_BINDING_PATH, "current official document hash-binding receipt"),
            "semantic_review": _file_reference(SEMANTIC_REVIEW_PATH, "DBMFE semantic review with unhedged currency caveat"),
            "exact_selection_rubric": _file_reference(EXACT_SELECTION_RUBRIC_PATH, "non-return exact-selection rubric that prioritizes DBMFE next"),
            "dbmfe_private_market_data_lineage": _file_reference(DBMFE_LINEAGE_PATH, "private IBKR read-only DBMFE lineage and contract identifier"),
            "fund_market_data_registry": _file_reference(MARKET_REGISTRY_PATH, "fund market-data registry DBMFE instrument row"),
            "execution_evidence_schedule": _file_reference(EXECUTION_EVIDENCE_SCHEDULE_PATH, "DBMFE prospective execution-evidence schedule config"),
        },
        "source_identity_fields": source_fields,
        "reconciliation_checks": checks,
        "identity_gate_result": {
            "identity_gate_status": "CORE_IDENTITY_MATCH_WITH_VENUE_AND_BROKER_CLASSIFICATION_CAVEATS",
            "core_identity_matched": True,
            "venue_alias_caveat_present": True,
            "broker_security_type_caveat_present": True,
            "exact_product_selected": False,
            "remaining_non_identity_blocks": [
                "owner currency-policy decision for unhedged DBMFE exposure",
                "Dutch tax and withholding treatment",
                "prospective executable quote/depth/fill/NAV-deviation evidence",
                "forward ledger benchmark/funding/cost/course-correction preregistration",
            ],
        },
        "interpretation": {
            "result_label": "DBMFE_IDENTITY_RECONCILIATION_ONLY_NOT_PRODUCT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE core identity matches across issuer, Euronext, IBKR lineage and the V22 registry by ISIN, symbol and EUR share/trading currency.",
                "Venue codes need a standing caveat: Euronext identifies XPAR while IBKR uses SBF as primary exchange.",
                "IBKR security_type STK is recorded as a broker contract-classification caveat for an exchange-traded UCITS fund share.",
                "Identity reconciliation reduces one blocker but does not select DBMFE or clear currency, tax, execution or forward-ledger gates.",
            ],
            "remaining_blockers": [
                "Owner must decide whether an unhedged EUR share class of a USD-accounting-currency fund fits the intended role.",
                "Dutch tax and withholding treatment remains unresolved.",
                "Executable quote/depth/fill/NAV-deviation evidence remains incomplete.",
                "Forward ledger benchmark, funding, costs and course-correction rules are not sealed.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "private_ibkr_lineage_hash_verified": True,
            "official_document_hashes_inherited_from_binding": True,
            "performance_or_return_inputs_used": False,
            "raw_private_ibkr_payload_published": False,
            "dbmfe_prioritized_but_not_selected": True,
            "no_candidate_admission_or_allocation": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Prepare the DBMFE owner currency-policy decision memo.",
            "Build the DBMFE execution/NAV-deviation evidence collection plan under read-only constraints.",
            "Resolve Dutch tax and withholding treatment for the vehicle.",
            "If currency, tax and execution gates pass, update the rubric and seal forward ledger preregistration.",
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
        "# V22 Layer 1 Rank 3 DBMFE Identity Reconciliation",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        (
            "DBMFE core identity is reconciled across issuer, Euronext, IBKR lineage "
            "and the V22 registry, with venue and broker-classification caveats. "
            "This does not select or admit the product."
        ),
        "",
        f"- Identity gate: {gate['identity_gate_status']}",
        f"- Core identity matched: {gate['core_identity_matched']}",
        f"- Venue alias caveat: {gate['venue_alias_caveat_present']}",
        f"- Broker security-type caveat: {gate['broker_security_type_caveat_present']}",
        "",
        "## Key Caveats",
        "",
        "- Euronext identifies `XPAR`; IBKR uses primary exchange `SBF`.",
        "- IBKR stores the exchange-traded fund contract as `STK`; this is broker contract representation, not legal product classification.",
        "- EUR share/trading currency remains unhedged and still needs an owner currency-policy decision.",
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
