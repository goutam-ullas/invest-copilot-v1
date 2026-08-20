"""Build V22 BNP managed-futures next-gate status artifact."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_bnp_managed_futures_next_gate as policy  # noqa: E402
from app.fund_policy.g1_bnp_liquidity import load_registry  # noqa: E402


AS_OF_DATE = "2026-08-19"
DOCS_ROOT = REPO_ROOT / "docs/fund"
CONFIG = REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_bnp_managed_futures.json"
PRIVATE_LIQUIDITY_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/g1-bnp-liquidity-v1"
OUTPUT_JSON = DOCS_ROOT / "v22-bnp-managed-futures-next-gate-status-v1-2026-08-19.json"
OUTPUT_MD = DOCS_ROOT / "v22-bnp-managed-futures-next-gate-status-v1-2026-08-19.md"

PUBLIC_REFS = {
    "bnp_execution_evidence_registry": CONFIG,
    "bnp_product_roster": DOCS_ROOT / "v17-g1-funded-managed-futures-roster-v1-2026-08-18.md",
    "bnp_product_route_evidence": DOCS_ROOT / "v17-g1-g2-product-route-evidence-v1-2026-08-18.json",
    "bnp_operational_document_receipt": DOCS_ROOT / "v17-g1-bnp-operational-document-receipt-v1-2026-08-18.json",
    "bnp_index_description_assessment": DOCS_ROOT / "v17-g1-bnp-index-description-assessment-v1-2026-08-18.md",
    "bnp_liquidity_series_installation": DOCS_ROOT / "v17-g1-bnp-liquidity-series-installation-receipt-v1-2026-08-18.json",
    "bnp_first_liquidity_observation": DOCS_ROOT / "v17-g1-bnp-liquidity-observation-v1-2026-08-18.json",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_reference(path: Path) -> dict[str, str]:
    return {"path": str(path.relative_to(REPO_ROOT)), "sha256": _sha256(path)}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _private_failure_receipts() -> list[dict[str, Any]]:
    failure_root = PRIVATE_LIQUIDITY_ROOT / "failures"
    if not failure_root.exists():
        return []
    records = []
    for path in sorted(failure_root.glob("*.json")):
        payload = _load_json(path)
        records.append(
            {
                "path": str(path.relative_to(REPO_ROOT)),
                "sha256": _sha256(path),
                "failed_at": payload.get("failed_at"),
                "failure_class": payload.get("failure_class"),
                "orders": payload.get("orders"),
                "trades": payload.get("trades"),
            }
        )
    return records


def build_artifact() -> dict[str, Any]:
    registry = load_registry(CONFIG)
    install = _load_json(PUBLIC_REFS["bnp_liquidity_series_installation"])
    one_off = _load_json(PUBLIC_REFS["bnp_first_liquidity_observation"])
    document_receipt = _load_json(PUBLIC_REFS["bnp_operational_document_receipt"])
    failures = _private_failure_receipts()
    invalid_development_observations = 0
    if (
        one_off.get("observation", {}).get("errors")
        or one_off.get("derived", {}).get("two_sided_depth_levels", {}).get("ask") != 5
        or one_off.get("derived", {}).get("two_sided_depth_levels", {}).get("bid") != 5
    ):
        invalid_development_observations = 1
    source_refs = {name: _file_reference(path) for name, path in PUBLIC_REFS.items()}
    if failures:
        source_refs["latest_private_failure_receipt"] = {
            "path": failures[-1]["path"],
            "sha256": failures[-1]["sha256"],
        }
    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "as_of_date": AS_OF_DATE,
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "candidate_id": "slate-v1-bnp-managed-futures-direct-evidence",
        "registry_idea_id": "v22-managed-futures-bnp-route",
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "source_references": source_refs,
        "instrument": {
            "name": "BNP Paribas Easy Managed Futures UCITS ETF C",
            "isin": registry["instrument"]["isin"],
            "symbol": registry["instrument"]["symbol"],
            "local_symbol": registry["instrument"]["local_symbol"],
            "con_id": registry["instrument"]["con_id"],
            "currency": registry["instrument"]["currency"],
            "primary_exchange": registry["instrument"]["primary_exchange"],
        },
        "gate_status": {
            "liquidity": {
                "status": "LIQUIDITY_CLOCK_ACTIVE_NO_COMPLETE_SESSION",
                "eligible_complete_sessions": 0,
                "invalid_development_observations": invalid_development_observations,
                "private_failure_receipts": len(failures),
                "latest_failure": failures[-1] if failures else None,
                "required_provisional_complete_sessions": install["gates"]["provisional_complete_sessions"],
                "required_full_complete_sessions": install["gates"]["full_complete_sessions"],
                "backfill_allowed": install["gates"]["backfill_allowed"],
                "interpretation": "The schedule is active, but no complete eligible session has been recorded.",
            },
            "documents": {
                "status": "PARTIAL_DOCUMENTS_BOUND",
                "bound_document_count": len(document_receipt.get("records", [])),
                "product_page_bound": True,
                "full_prospectus_status": "UNRESOLVED_NOTICE_ONLY",
                "latest_bound_notice_date": "2026-08-04",
                "interpretation": "The current receipt binds a prospectus notice and umbrella reports, but not a current full prospectus/supplement package for the exact product.",
            },
            "methodology": {
                "status": "REQUEST_REQUIRED_NOT_COMPLETE",
                "known_index_identity": "BNP PARIBAS CROSS ASSET TREND ALLOCATOR ER U COMMODITY INDEX / BNPXCTUC Index",
                "current_bound_assessment": "financial index description assessed; complete methodology/rules still required",
                "required_action": "Send one bounded request for the complete BNPXCTUC methodology/rules and record the outcome.",
            },
            "account_eligibility": {
                "status": "UNRESOLVED_NO_ACCOUNT_MUTATION",
                "contract_resolution": "IBKR contract identity exists, but exact-account eligibility remains unresolved.",
                "allowed_next_step": "Read-only eligibility evidence only; no order ticket, preview, allocation or account mutation.",
            },
        },
        "aggregate_results": {
            "current_decision": "CONTINUE_DIRECT_EVIDENCE_COLLECTION_ONLY",
            "return_test_status": "BLOCKED_BEFORE_DIRECT_DATA_FITNESS",
            "pilot_readiness": "NOT_READY_FOR_PILOT",
            "capital_authority_present": False,
            "open_blockers": [
                "zero complete eligible liquidity sessions",
                "full product prospectus/supplement package unresolved",
                "complete BNPXCTUC methodology/rules unresolved",
                "exact-account eligibility unresolved",
                "exact live NAV/index history sufficiency unresolved",
            ],
        },
        "next_actions": [
            "Let the installed liquidity schedule continue until five complete eligible sessions exist.",
            "Request and bind the complete BNPXCTUC methodology/rules once.",
            "Acquire current full prospectus/supplement status for the exact product.",
            "Resolve exact-account eligibility through read-only evidence only.",
            "Do not run an after-cost return test until direct data fitness is complete.",
        ],
    }


def write_markdown(artifact: dict[str, Any]) -> None:
    liquidity = artifact["gate_status"]["liquidity"]
    documents = artifact["gate_status"]["documents"]
    methodology = artifact["gate_status"]["methodology"]
    account = artifact["gate_status"]["account_eligibility"]
    lines = [
        "# V22 BNP Managed-Futures Next-Gate Status V1",
        "",
        f"**Date:** {artifact['as_of_date']}",
        f"**Status:** `{artifact['status']}`",
        "",
        "## Result",
        "",
        "The BNP managed-futures route remains a direct-evidence candidate only. It is not ready for a return test or pilot package.",
        "",
        "## Gate Status",
        "",
        f"- Liquidity: {liquidity['eligible_complete_sessions']} complete eligible sessions out of {liquidity['required_provisional_complete_sessions']} provisional required; {liquidity['private_failure_receipts']} private failure receipt(s) recorded.",
        f"- Documents: {documents['status']}; full prospectus status is `{documents['full_prospectus_status']}`.",
        f"- Methodology: `{methodology['status']}`.",
        f"- Account eligibility: `{account['status']}`.",
        "",
        "## Open Blockers",
        "",
    ]
    for blocker in artifact["aggregate_results"]["open_blockers"]:
        lines.append(f"- {blocker}")
    lines.extend(["", "## Next Actions", ""])
    for action in artifact["next_actions"]:
        lines.append(f"- {action}")
    lines.extend(
        [
            "",
            "## Authority",
            "",
            "This status package binds direct-evidence blockers only. It does not admit BNP, authorize a pilot, allocate, place orders or trade.",
            "",
        ]
    )
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    OUTPUT_JSON.write_text(json.dumps(artifact, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="ascii")
    write_markdown(artifact)
    errors = policy.validate_bnp_next_gate(OUTPUT_JSON)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(policy.summarize_bnp_next_gate(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
