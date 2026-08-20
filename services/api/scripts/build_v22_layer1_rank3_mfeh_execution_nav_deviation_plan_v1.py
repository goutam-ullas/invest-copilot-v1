"""Build the V22 Rank 3 MFEH execution/NAV-deviation plan draft."""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys
from datetime import datetime
from typing import Any, Mapping
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import v22_layer1_rank3_mfeh_execution_nav_deviation_plan as policy  # noqa: E402
from app.fund_policy.execution_evidence_schedule import (  # noqa: E402
    MINIMUM_CALENDAR_DAYS,
    MINIMUM_REGULAR_SESSIONS,
    PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS,
    PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS,
)


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = DOCS_ROOT / "v22-layer1-rank3-mfeh-execution-nav-deviation-plan-v1-2026-08-20.md"

IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-identity-reconciliation-v1-2026-08-20.json"
MFEH_NAV_SNAPSHOT_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-nav-snapshot-v1-2026-08-20.json"
DOCUMENT_BINDING_PATH = DOCS_ROOT / "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
CONTROLLED_TRANSLATION_REVIEW_PATH = DOCS_ROOT / "v22-layer1-rank3-mfeh-controlled-translation-review-v1-2026-08-20.json"
MARKET_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
EXECUTION_REGISTRY_PATH = REPO_ROOT / "services/api/config/fund_execution/pilot_project_owner_personal_fund.json"
EXECUTION_EVIDENCE_SCHEDULE_PATH = REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
EXECUTION_EVIDENCE_BUILDER_PATH = REPO_ROOT / "services/api/app/fund_policy/execution_evidence.py"
EXECUTION_EVIDENCE_SCHEDULER_PATH = REPO_ROOT / "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"
EXECUTION_EVIDENCE_COLLECTOR_PATH = REPO_ROOT / "services/api/scripts/collect_ibkr_execution_evidence.py"


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _instrument(payload: Mapping[str, Any], instrument_id: str) -> dict[str, Any]:
    matches = [
        item for item in payload["instruments"]
        if item.get("instrument_id") == instrument_id
    ]
    if len(matches) != 1:
        raise ValueError(f"instrument not unique: {instrument_id}")
    return dict(matches[0])


def _candidate(payload: Mapping[str, Any], instrument_id: str) -> dict[str, Any]:
    matches = [
        item for item in payload["candidates"]
        if item.get("instrument_id") == instrument_id
    ]
    if len(matches) != 1:
        raise ValueError(f"execution candidate not unique: {instrument_id}")
    return dict(matches[0])


def build_artifact() -> dict[str, Any]:
    identity = _load_json(IDENTITY_RECONCILIATION_PATH)
    nav_snapshot = _load_json(MFEH_NAV_SNAPSHOT_PATH)
    market_registry = _load_json(MARKET_REGISTRY_PATH)
    execution_registry = _load_json(EXECUTION_REGISTRY_PATH)
    schedule = _load_json(EXECUTION_EVIDENCE_SCHEDULE_PATH)
    if identity["identity_gate_result"]["core_identity_matched"] is not True:
        raise ValueError("MFEH identity reconciliation not complete")
    if nav_snapshot["status"] != "mfeh_official_nav_snapshot_bound_from_existing_archive_no_selection":
        raise ValueError("MFEH NAV snapshot is not bound")
    market_row = _instrument(market_registry, "managed-futures-imgp-mfeh")
    execution_candidate = _candidate(execution_registry, "managed-futures-imgp-mfeh")
    if execution_candidate["isin"] != market_row["isin"]:
        raise ValueError("MFEH execution candidate and market row mismatch")
    current_schedule_contains = any(
        item.get("instrument_id") == "managed-futures-imgp-mfeh"
        for item in schedule.get("roster", [])
    )
    if current_schedule_contains:
        raise ValueError("MFEH is already on the live execution-evidence schedule")
    nav = nav_snapshot["nav_fact"]
    source = nav_snapshot["source_binding"]
    roster = {
        "instrument_id": market_row["instrument_id"],
        "isin": market_row["isin"],
        "con_id": market_row["con_id"],
        "symbol": market_row["symbol"],
        "venue_scope": "PRIMARY",
        "exchange": market_row["exchange"],
        "primary_exchange": market_row["primary_exchange"],
        "depth_rows": 5,
        "enabled_if_activated": True,
        "activation_state": "DRAFT_NOT_ACTIVE",
        "venue_caveat": (
            "IBKR lists MFEH as SMART with primary exchange IBIS2; treat IBIS2 as the "
            "broker venue alias for Xetra evidence routing, not as product selection."
        ),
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
            "mfeh_identity_reconciliation": _file_reference(
                IDENTITY_RECONCILIATION_PATH,
                "MFEH issuer/exchange/IBKR identity reconciliation",
            ),
            "mfeh_nav_snapshot": _file_reference(
                MFEH_NAV_SNAPSHOT_PATH,
                "MFEH official NAV snapshot from bound issuer page",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "official issuer and exchange document byte binding",
            ),
            "controlled_translation_review": _file_reference(
                CONTROLLED_TRANSLATION_REVIEW_PATH,
                "controlled German-KID translation review for research only",
            ),
            "fund_market_data_registry": _file_reference(
                MARKET_REGISTRY_PATH,
                "market-data registry row carrying MFEH IBKR contract identifiers",
            ),
            "fund_execution_registry": _file_reference(
                EXECUTION_REGISTRY_PATH,
                "execution registry candidate row for MFEH",
            ),
            "execution_evidence_schedule_current": _file_reference(
                EXECUTION_EVIDENCE_SCHEDULE_PATH,
                "current read-only execution-evidence schedule; MFEH not active",
            ),
            "execution_evidence_builder": _file_reference(
                EXECUTION_EVIDENCE_BUILDER_PATH,
                "read-only execution observation validator",
            ),
            "execution_evidence_scheduler": _file_reference(
                EXECUTION_EVIDENCE_SCHEDULER_PATH,
                "pre-registered scheduler for due quote/depth observations",
            ),
            "execution_evidence_collector": _file_reference(
                EXECUTION_EVIDENCE_COLLECTOR_PATH,
                "restricted IBKR quote/depth collector",
            ),
        },
        "mfeh_roster_draft": roster,
        "current_schedule_status": {
            "execution_gate_status": "NOT_SCHEDULED_NO_OBSERVATIONS",
            "current_schedule_contains_mfeh": False,
            "schedule_activation_required": True,
            "eligible_observations": 0,
            "invalid_observations": 0,
            "all_enabled_slots_gate_satisfied": False,
        },
        "nav_source_probe": {
            "source_status": "BOUND_ISSUER_SNAPSHOT_CONTAINS_NAV_FIELD",
            "source_document_id": "mfeh_product_page_issuer_html",
            "source_archive_sha256": source["private_archive"]["sha256"],
            "nav_currency": nav["nav_currency"],
            "nav_value": nav["nav_value"],
            "nav_as_of_date": nav["nav_as_of_date"],
            "paired_quote_depth_available": False,
            "use_status": "HASH_BOUND_NAV_FACT_AVAILABLE_NOT_NAV_DEVIATION_GATE_EVIDENCE",
        },
        "measurement_protocol": {
            "quote_depth_evidence": {
                "collector": "run_scheduled_ibkr_execution_evidence.py",
                "venue_scope": "PRIMARY",
                "sample_labels": ["session_25", "session_50", "session_75"],
                "maximum_target_deviation_seconds": 300,
                "depth_rows": 5,
                "private_storage_only": True,
                "no_backfill": True,
                "activation_requires_owner_authorization": True,
            },
            "nav_deviation_formula": {
                "official_nav_requirement": (
                    "Archive issuer NAV source bytes for each observation date and publish only "
                    "hash-bound NAV date/currency/value fields."
                ),
                "mid_price_formula": "mid=(bid+ask)/2 using the retained simultaneous quote.",
                "half_spread_bps_formula": "half_spread_bps=((ask-bid)/mid)*10000/2.",
                "nav_deviation_bps_formula": "nav_deviation_bps=((mid-official_nav_per_share)/official_nav_per_share)*10000.",
                "nav_staleness_rule": "official NAV must be dated no later than two business days before the quote sample.",
                "currency_rule": "NAV and quote must both be EUR.",
            },
            "minimum_evidence_window": {
                "provisional_regular_sessions": PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS,
                "provisional_calendar_days": PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS,
                "full_regular_sessions": MINIMUM_REGULAR_SESSIONS,
                "full_calendar_days": MINIMUM_CALENDAR_DAYS,
            },
            "review_bands": {
                "median_half_spread_bps_review_limit": 15.0,
                "p95_half_spread_bps_review_limit": 50.0,
                "median_abs_nav_deviation_bps_review_limit": 50.0,
                "p95_abs_nav_deviation_bps_review_limit": 150.0,
                "review_band_status": "PRE_REGISTERED_REVIEW_BANDS_NOT_SELECTION_THRESHOLDS",
            },
            "hard_fail_conditions": [
                "any account, portfolio, order, execution or trade request",
                "live MFEH market-data collection before explicit owner schedule activation",
                "locked/crossed or one-sided quote retained as clean evidence",
                "quote/depth top-of-book mismatch retained as clean evidence",
                "NAV source missing, stale, unhashable or currency-unreconciled",
                "raw private observation rows published into public docs",
            ],
        },
        "guardrails": {
            "allowed_requests_after_activation": [
                "contract_details",
                "quote_depth_market_data",
            ],
            "forbidden_requests": [
                "account_portfolio",
                "orders",
                "executions",
                "trades",
                "broad_account_sync",
            ],
            "activation_boundary": (
                "This artifact drafts the MFEH schedule addition only; owner must separately "
                "authorize live read-only schedule activation before any MFEH market-data run."
            ),
            "runtime_attestation": (
                "Any future live run must carry a current within-24-hours read-only Gateway "
                "attestation with the same owner evidence reference/hash."
            ),
            "publication_boundary": (
                "Public artifacts may publish counts, hashes, NAV facts and summary statistics; "
                "raw IBKR observations remain private."
            ),
            "selection_boundary": (
                "Passing this plan or activating a read-only schedule cannot select MFEH while "
                "tax, execution/NAV-deviation and pilot gates remain open."
            ),
        },
        "interpretation": {
            "result_label": "EXECUTION_NAV_DEVIATION_PLAN_ONLY_NOT_PRODUCT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "MFEH has a draft read-only execution-evidence route but is not active on the live schedule.",
                "The official issuer NAV field is hash-bound and can support future NAV-deviation pairing.",
                "No MFEH quote/depth observations have been collected for this gate.",
                "Quote/depth evidence measures executable friction; it is not fill evidence unless a later owner-authorized pilot creates real fill records.",
            ],
            "remaining_blockers": [
                "Owner must decide whether to activate the MFEH read-only execution-evidence schedule.",
                "Collect paired MFEH quote/depth observations in future pre-registered windows if activated.",
                "Obtain authenticated Dutch tax and withholding response before any exact-selection update.",
                "Seal forward-ledger benchmark, funding, cost and course-correction rules before any pilot.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "mfeh_identity_bound": True,
            "mfeh_nav_snapshot_bound": True,
            "schedule_draft_bound": True,
            "schedule_activation_not_granted": True,
            "private_raw_observations_published": False,
            "performance_or_return_inputs_used": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Ask owner whether to activate MFEH read-only schedule collection alongside DBMFE.",
            "If activated, add the MFEH roster row to the execution-evidence schedule and collect only future due windows.",
            "Pair any eligible quote/depth observations with official NAV snapshots dated within the staleness rule.",
            "Keep exact selection, admission, allocation, orders and trades closed until separate gates pass.",
        ],
    }
    issues = policy.validate_execution_nav_deviation_plan(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: pathlib.Path, payload: Mapping[str, Any]) -> None:
    status = payload["current_schedule_status"]
    nav = payload["nav_source_probe"]
    roster = payload["mfeh_roster_draft"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH Execution/NAV-Deviation Plan",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Status",
        "",
        f"- Execution gate: {status['execution_gate_status']}",
        f"- MFEH active on current schedule: {status['current_schedule_contains_mfeh']}",
        f"- Schedule activation required: {status['schedule_activation_required']}",
        f"- Draft venue: {roster['exchange']} / {roster['primary_exchange']}",
        "",
        "## NAV Probe",
        "",
        f"- Issuer NAV field found: {nav['nav_currency']} {nav['nav_value']} as of {nav['nav_as_of_date']}",
        "- Use status: hash-bound NAV fact available, not NAV-deviation gate evidence",
        "",
        "## Measurement",
        "",
        "- Quote/depth: PRIMARY venue, session_25/session_50/session_75, 5-minute tolerance, no backfill.",
        "- Live collection is not activated by this artifact; owner activation is required.",
        "- Review bands are pre-registered diagnostics, not selection thresholds.",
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


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_execution_nav_deviation_plan(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
