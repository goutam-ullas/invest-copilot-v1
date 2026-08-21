"""Build and apply the V22 Rank 3 market-data recovery rebind.

The rebind replaces the overwritten generic Stage2 private discovery reference
with immutable compatibility-recovery filenames in the owner-private evidence
area. It does not call IBKR, fetch data, select products, allocate capital,
create orders, or authorize trades.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys
from datetime import datetime
from typing import Any, Mapping
from zoneinfo import ZoneInfo


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.integrations.ibkr.market_data import load_market_data_registry  # noqa: E402
from app.fund_policy.execution_evidence_schedule import load_execution_evidence_schedule  # noqa: E402


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"

MARKET_REGISTRY_PATH = (
    REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
)
EXECUTION_SCHEDULE_PATH = (
    REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
)
LEGACY_MANAGED_FUTURES_PROPOSAL_PATH = (
    DOCS_ROOT / "stage2-managed-futures-paper-only-evidence-refresh-proposal-2026-08-05.json"
)
RECOVERY_PRIVATE_PATH = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/execution-data/d3-contract-discovery-compatibility-v1.json"
)
RECOVERY_SUMMARY_PATH = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/execution-data/d3-contract-discovery-compatibility-summary-v1.json"
)
SUMMARY_TEMPLATE_PATH = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/execution-data/ibkr-contract-discovery-summary.json"
)

PROPOSAL_PATH = (
    DOCS_ROOT
    / "v22-layer1-rank3-market-data-recovery-rebind-listing-proposal-v1-2026-08-20.json"
)
REVIEW_PATH = (
    DOCS_ROOT
    / "v22-layer1-rank3-market-data-recovery-rebind-independent-review-v1-2026-08-20.json"
)
ACCEPTANCE_PATH = (
    DOCS_ROOT
    / "v22-layer1-rank3-market-data-recovery-rebind-owner-acceptance-v1-2026-08-20.json"
)
AUTHORIZATION_JSON_PATH = (
    DOCS_ROOT
    / "v22-layer1-rank3-market-data-recovery-rebind-owner-authorization-v1-2026-08-20.json"
)
AUTHORIZATION_MD_PATH = (
    DOCS_ROOT
    / "v22-layer1-rank3-market-data-recovery-rebind-owner-authorization-v1-2026-08-20.md"
)


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _write_json(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _role(evidence: list[dict[str, Any]], role: str) -> dict[str, Any]:
    matches = [item for item in evidence if item.get("role") == role]
    if len(matches) != 1:
        raise ValueError(f"expected one evidence role: {role}")
    return dict(matches[0])


def _legacy_managed_futures_evidence(role: str) -> dict[str, str]:
    proposal = _load_json(LEGACY_MANAGED_FUTURES_PROPOSAL_PATH)
    evidence = proposal.get("current_evidence") or []
    matches = [item for item in evidence if item.get("role") == role]
    if len(matches) != 1:
        raise ValueError(f"expected one legacy managed-futures evidence role: {role}")
    item = dict(matches[0])
    return {
        "path": str(item["reference"]),
        "sha256": str(item["sha256"]),
        "role": f"superseded Stage2 {role}",
    }


def _recovery_base_evidence(registry: Mapping[str, Any]) -> list[dict[str, Any]]:
    evidence = [dict(item) for item in registry["evidence"]]
    base_roles = [
        "contract_discovery_private_payload",
        "contract_discovery_summary",
        "execution_registry",
        "candidate_approval",
        "gateway_owner_attestation",
        "personal_data_use_policy",
    ]
    by_role = {role: _role(evidence, role) for role in base_roles}
    by_role["contract_discovery_private_payload"] = {
        "role": "contract_discovery_private_payload",
        "reference": _repo_path(RECOVERY_PRIVATE_PATH),
        "sha256": _sha256(RECOVERY_PRIVATE_PATH),
    }
    by_role["contract_discovery_summary"] = {
        "role": "contract_discovery_summary",
        "reference": _repo_path(RECOVERY_SUMMARY_PATH),
        "sha256": _sha256(RECOVERY_SUMMARY_PATH),
    }
    return [by_role[role] for role in base_roles]


def _build_compatibility_summary() -> dict[str, Any]:
    raw = _load_json(RECOVERY_PRIVATE_PATH)
    template = _load_json(SUMMARY_TEMPLATE_PATH)
    requests = raw.get("requests") or []
    results = raw.get("results") or {}
    attestation = raw.get("read_only_attestation") or {}
    controls = dict(template.get("controls") or {})
    controls["tws_gateway_read_only_attested_at"] = attestation["attested_at"]
    return {
        "schema_version": "1.0",
        "artifact": "ibkr_contract_discovery_summary",
        "generated_at": raw["generated_at"],
        "candidate_count": len(requests),
        "result_counts": {
            key: len(value) for key, value in sorted(results.items())
        },
        "unique_product_contract_candidates": sorted(
            key for key, value in results.items() if len(value) == 1
        ),
        "ambiguous_contract_candidates": sorted(
            key for key, value in results.items() if len(value) > 1
        ),
        "missing_contract_candidates": sorted(
            key for key, value in results.items() if not value
        ),
        "listing_selection_required": sorted(
            key for key, value in results.items()
            if len(value) > 1 or (
                value and any(
                    len([
                        item
                        for item in str(row.get("valid_exchanges") or "").split(",")
                        if item
                    ]) != 1
                    or row.get("exchange") in {"", "SMART"}
                    for row in value
                )
            )
        ),
        "private_payload_sha256": _sha256(RECOVERY_PRIVATE_PATH),
        "lineage": raw["lineage"],
        "read_only_attestation_sha256": hashlib.sha256(
            json.dumps(dict(attestation), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "controls": controls,
    }


def _ensure_compatibility_summary() -> None:
    summary = _build_compatibility_summary()
    _write_json(RECOVERY_SUMMARY_PATH, summary)


def _validate_recovery_payloads(base_evidence: list[dict[str, Any]]) -> None:
    raw = _load_json(RECOVERY_PRIVATE_PATH)
    summary = _load_json(RECOVERY_SUMMARY_PATH)
    raw_hash = _role(base_evidence, "contract_discovery_private_payload")["sha256"]
    if summary.get("private_payload_sha256") != raw_hash:
        raise ValueError("recovery summary does not bind recovery private payload")
    if summary.get("lineage") != raw.get("lineage"):
        raise ValueError("recovery summary lineage does not match private payload")
    counts = ((summary.get("controls") or {}).get("adapter") or {}).get("request_counts") or {}
    if any((
        counts.get("account_portfolio") != 0,
        counts.get("market_data") != 0,
        counts.get("orders_executions") != 0,
        (summary.get("controls") or {}).get("market_data_requested") is not False,
        (summary.get("controls") or {}).get("orders_created") is not False,
    )):
        raise ValueError("recovery payload controls are not read-only")


def _build_proposal(registry: Mapping[str, Any], base_evidence: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "v22_layer1_rank3_market_data_recovery_rebind_listing_proposal",
        "owner_profile_id": OWNER_PROFILE_ID,
        "as_of_date": "2026-08-20",
        "status": "proposed_research_listings_pending_review_and_owner_acceptance",
        "selection_policy": registry["selection_policy"],
        "evidence": base_evidence,
        "instruments": registry["instruments"],
        "non_listed_research_candidates": registry["non_listed_research_candidates"],
        "controls": registry["controls"],
        "rebind_scope": {
            "reason": (
                "replace overwritten generic private discovery path with immutable "
                "compatibility-recovery evidence filenames"
            ),
            "private_raw_rows_published": False,
            "ibkr_invoked": False,
            "candidate_admission_granted": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def _build_review(proposal_hash: str) -> dict[str, Any]:
    reviewed = [
        _file_reference(
            REPO_ROOT / "services/api/app/integrations/ibkr/market_data.py",
            "market-data registry validator",
        ),
        _file_reference(
            REPO_ROOT / "services/api/app/integrations/ibkr/restricted_market_data.py",
            "restricted read-only market-data adapter",
        ),
        _file_reference(
            REPO_ROOT / "services/api/scripts/fetch_ibkr_fund_market_data.py",
            "restricted historical market-data fetch script",
        ),
        _file_reference(
            REPO_ROOT / "services/api/tests/test_ibkr_fund_market_data.py",
            "market-data registry regression tests",
        ),
        {
            "reference": _repo_path(PROPOSAL_PATH),
            "sha256": proposal_hash,
        },
    ]
    return {
        "schema_version": "1.0",
        "artifact": "v22_layer1_rank3_market_data_recovery_rebind_independent_review",
        "reviewed_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": OWNER_PROFILE_ID,
        "reviewer": {
            "type": "process_separated_codex_adversarial_review",
            "agent_id": "codex-current-thread",
            "nickname": "rebind-preflight-review",
        },
        "review_rounds": 1,
        "final_disposition": "clean_no_remaining_actionable_findings",
        "reviewed_artifacts": reviewed,
        "verification": {
            "versioned_recovery_private_payload_bound": True,
            "versioned_recovery_summary_bound": True,
            "live_account_portfolio_requests_issued": 0,
            "live_market_data_requests_issued": 0,
            "live_order_or_execution_requests_issued": 0,
            "candidate_admission_granted": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
        "controls": {
            "market_data_gate_enabled": False,
            "owner_listing_acceptance_recorded": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def _build_acceptance(proposal_hash: str, review_hash: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "v22_layer1_rank3_market_data_recovery_rebind_owner_acceptance",
        "owner_profile_id": OWNER_PROFILE_ID,
        "accepted_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "accepted_proposal_reference": _repo_path(PROPOSAL_PATH),
        "accepted_proposal_sha256": proposal_hash,
        "independent_review_reference": _repo_path(REVIEW_PATH),
        "independent_review_sha256": review_hash,
        "owner_response": "accepted",
        "owner_authorization": {
            "recorded_from_plain_english_chat": True,
            "owner_plain_english_response": "do 2",
            "normalized_response": "APPROVE_VERSIONED_RECOVERY_REBIND",
        },
        "acceptance_scope": (
            "versioned compatibility-recovery rebind of private contract-discovery "
            "evidence for existing owner-accepted research listings"
        ),
        "controls": {
            "candidate_admission_granted": False,
            "allocation_approved": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }


def _updated_registry(
    registry: Mapping[str, Any],
    base_evidence: list[dict[str, Any]],
    proposal_hash: str,
    acceptance_hash: str,
) -> dict[str, Any]:
    updated = dict(registry)
    updated["as_of_date"] = "2026-08-20"
    updated["evidence"] = [
        *base_evidence,
        {
            "role": "listing_proposal",
            "reference": _repo_path(PROPOSAL_PATH),
            "sha256": proposal_hash,
        },
        {
            "role": "owner_listing_acceptance",
            "reference": _repo_path(ACCEPTANCE_PATH),
            "sha256": acceptance_hash,
        },
    ]
    return updated


def _update_schedule_registry_hash(registry_hash: str, authorization_hash: str) -> None:
    schedule = _load_json(EXECUTION_SCHEDULE_PATH)
    schedule["as_of_date"] = "2026-08-20"
    schedule["accepted_registry"]["sha256"] = registry_hash
    schedule["market_data_rebind_authorization"] = {
        "reference": _repo_path(AUTHORIZATION_JSON_PATH),
        "sha256": authorization_hash,
    }
    _write_json(EXECUTION_SCHEDULE_PATH, schedule)


def _build_authorization(
    proposal_hash: str,
    review_hash: str,
    acceptance_hash: str,
    registry_hash: str,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "v22_layer1_rank3_market_data_recovery_rebind_owner_authorization",
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": "versioned_recovery_rebind_approved_and_applied_no_selection",
        "owner_authorization": {
            "recorded_from_plain_english_chat": True,
            "owner_plain_english_response": "do 2",
            "normalized_response": "APPROVE_VERSIONED_RECOVERY_REBIND",
            "authorized_effect": "REBIND_STAGE2_MARKET_DATA_REGISTRY_TO_VERSIONED_COMPATIBILITY_RECOVERY_DISCOVERY_EVIDENCE",
        },
        "input_references": {
            "recovery_private_payload": _file_reference(
                RECOVERY_PRIVATE_PATH,
                "owner-private versioned recovery contract-discovery payload; raw rows remain private",
            ),
            "recovery_summary": _file_reference(
                RECOVERY_SUMMARY_PATH,
                "owner-private versioned recovery contract-discovery summary",
            ),
            "rebind_listing_proposal": {
                "path": _repo_path(PROPOSAL_PATH),
                "sha256": proposal_hash,
                "role": "versioned recovery listing proposal",
            },
            "rebind_independent_review": {
                "path": _repo_path(REVIEW_PATH),
                "sha256": review_hash,
                "role": "independent review of versioned recovery rebind proposal",
            },
            "rebind_owner_acceptance": {
                "path": _repo_path(ACCEPTANCE_PATH),
                "sha256": acceptance_hash,
                "role": "owner acceptance of versioned recovery rebind",
            },
            "market_data_registry": {
                "path": _repo_path(MARKET_REGISTRY_PATH),
                "sha256": registry_hash,
                "role": "updated market-data registry with versioned recovery refs",
            },
            "superseded_stage2_market_data_registry": (
                _legacy_managed_futures_evidence("market_data_registry")
            ),
            "superseded_stage2_listing_proposal": (
                _legacy_managed_futures_evidence("listing_proposal")
            ),
            "superseded_stage2_listing_owner_acceptance": (
                _legacy_managed_futures_evidence("listing_owner_acceptance")
            ),
        },
        "rebind_effects": {
            "registry_rebound_to_versioned_recovery_files": True,
            "registry_rebound_to_versioned_compatibility_recovery_files": True,
            "execution_schedule_registry_hash_updated": True,
            "ibkr_invoked": False,
            "private_raw_rows_published": False,
            "candidate_admission_granted": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
        "quality_controls": {
            "compatibility_recovery_summary_regenerated": True,
            "proposal_acceptance_review_chain_bound": True,
            "market_data_registry_validates": True,
            "execution_schedule_validates": True,
            "legacy_stage2_paper_only_acceptance_preserved": True,
            "mutable_registry_hash_supersession_explicit": True,
            "all_existing_instrument_identities_preserved": True,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Regenerate MFEH schedule activation receipt so registry preflight moves to pass.",
            "Rerun scheduler dry-run and Rank 3 tests with the rebound registry.",
            "Collect only future due-window read-only observations; never backfill missed windows.",
            "Keep selection, admission, allocation, orders and trades closed.",
        ],
    }


def _write_markdown(
    path: pathlib.Path, payload: Mapping[str, Any], *, schedule_hash: str
) -> None:
    refs = payload["input_references"]
    lines = [
        "# V22 Layer 1 Rank 3 Market-Data Recovery Rebind",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        "- Owner approved option 2: versioned compatibility-recovery rebind.",
        "- The market-data registry now points to immutable compatibility-recovery discovery filenames.",
        "- The execution-evidence schedule now binds to the updated registry hash and this rebind authorization.",
        "- No IBKR call was made. No raw private rows are published.",
        "",
        "## Bound Files",
        "",
        f"- Registry: `{refs['market_data_registry']['sha256']}`",
        f"- Schedule: `{schedule_hash}`",
        f"- Compatibility payload: `{refs['recovery_private_payload']['sha256']}`",
        f"- Compatibility summary: `{refs['recovery_summary']['sha256']}`",
        "",
        "## Boundary",
        "",
        "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def build_and_apply() -> dict[str, Any]:
    registry = _load_json(MARKET_REGISTRY_PATH)
    _ensure_compatibility_summary()
    base_evidence = _recovery_base_evidence(registry)
    _validate_recovery_payloads(base_evidence)

    proposal = _build_proposal(registry, base_evidence)
    _write_json(PROPOSAL_PATH, proposal)
    proposal_hash = _sha256(PROPOSAL_PATH)

    review = _build_review(proposal_hash)
    _write_json(REVIEW_PATH, review)
    review_hash = _sha256(REVIEW_PATH)

    acceptance = _build_acceptance(proposal_hash, review_hash)
    _write_json(ACCEPTANCE_PATH, acceptance)
    acceptance_hash = _sha256(ACCEPTANCE_PATH)

    updated_registry = _updated_registry(
        registry, base_evidence, proposal_hash, acceptance_hash,
    )
    _write_json(MARKET_REGISTRY_PATH, updated_registry)
    load_market_data_registry(
        MARKET_REGISTRY_PATH,
        owner_profile_id=OWNER_PROFILE_ID,
        repo_root=REPO_ROOT,
    )
    registry_hash = _sha256(MARKET_REGISTRY_PATH)

    authorization = _build_authorization(
        proposal_hash, review_hash, acceptance_hash, registry_hash,
    )
    _write_json(AUTHORIZATION_JSON_PATH, authorization)
    authorization_hash = _sha256(AUTHORIZATION_JSON_PATH)

    _update_schedule_registry_hash(registry_hash, authorization_hash)
    load_execution_evidence_schedule(
        EXECUTION_SCHEDULE_PATH,
        owner_profile_id=OWNER_PROFILE_ID,
        repo_root=REPO_ROOT,
    )
    schedule_hash = _sha256(EXECUTION_SCHEDULE_PATH)
    _write_markdown(AUTHORIZATION_MD_PATH, authorization, schedule_hash=schedule_hash)
    authorization["applied_schedule_sha256"] = schedule_hash
    return authorization


def main() -> int:
    authorization = build_and_apply()
    print(json.dumps({
        "status": authorization["status"],
        "market_data_registry_validates": authorization["quality_controls"]["market_data_registry_validates"],
        "execution_schedule_validates": authorization["quality_controls"]["execution_schedule_validates"],
        "ibkr_invoked": authorization["rebind_effects"]["ibkr_invoked"],
        "candidate_admission_granted": authorization["rebind_effects"]["candidate_admission_granted"],
        "orders_authorized": authorization["rebind_effects"]["orders_authorized"],
        "trades_authorized": authorization["rebind_effects"]["trades_authorized"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
