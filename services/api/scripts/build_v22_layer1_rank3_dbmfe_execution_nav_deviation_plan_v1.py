from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
from collections import Counter
from datetime import datetime
from typing import Any, Mapping
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy import v22_layer1_rank3_dbmfe_execution_nav_deviation_plan as policy  # noqa: E402
from app.fund_policy.execution_evidence_schedule import (  # noqa: E402
    MINIMUM_CALENDAR_DAYS,
    MINIMUM_REGULAR_SESSIONS,
    PROVISIONAL_RESEARCH_MINIMUM_CALENDAR_DAYS,
    PROVISIONAL_RESEARCH_MINIMUM_REGULAR_SESSIONS,
    execution_evidence_gate_status,
    load_execution_evidence_schedule,
    retained_observations,
)


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS_ROOT = REPO_ROOT / "docs/fund"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
DBMFE_SLOT_ID = "managed-futures-imgp-r-eur|PRIMARY"

CURRENCY_POLICY_MEMO_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-currency-policy-decision-memo-v1-2026-08-20.json"
)
IDENTITY_RECONCILIATION_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-identity-reconciliation-v1-2026-08-20.json"
)
DOCUMENT_BINDING_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-managed-futures-official-document-binding-v1-2026-08-20.json"
)
EXECUTION_EVIDENCE_SCHEDULE_PATH = REPO_ROOT / (
    "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
)
MARKET_REGISTRY_PATH = REPO_ROOT / (
    "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
)
EXECUTION_EVIDENCE_BUILDER_PATH = REPO_ROOT / (
    "services/api/app/fund_policy/execution_evidence.py"
)
EXECUTION_EVIDENCE_SCHEDULER_PATH = REPO_ROOT / (
    "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"
)
EXECUTION_EVIDENCE_COLLECTOR_PATH = REPO_ROOT / (
    "services/api/scripts/collect_ibkr_execution_evidence.py"
)
NAV_SNAPSHOT_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-nav-snapshot-v1-2026-08-20.json"
)
GUARDED_SCHEDULER_RECEIPT_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-scheduler-run-receipt-2026-08-20.json"
)

OUTPUT_JSON_PATH = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.md"
)


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: pathlib.Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _document_binding(document_id: str) -> Mapping[str, Any]:
    payload = _load_json(DOCUMENT_BINDING_PATH)
    matches = [
        item for item in payload["document_bindings"]
        if item.get("document_id") == document_id
    ]
    if len(matches) != 1:
        raise ValueError(f"document binding not unique: {document_id}")
    return matches[0]


def _public_reason(value: str) -> str:
    reason = str(value)
    if reason.startswith("invalid retained observation"):
        if "private execution observation schema is invalid" in reason:
            return "private_execution_observation_schema_invalid"
        if "private execution observation external lineage mismatch" in reason:
            return "private_execution_observation_external_lineage_mismatch"
        if "private execution observation derived fields do not reproduce" in reason:
            return "private_execution_observation_derived_fields_do_not_reproduce"
        return "invalid_retained_observation_schema_or_lineage"
    return re.sub(r"[^a-zA-Z0-9_| -]", "_", reason)[:120]


def _current_status(config_path: pathlib.Path) -> dict[str, Any]:
    config = load_execution_evidence_schedule(
        config_path, owner_profile_id=OWNER_PROFILE_ID, repo_root=REPO_ROOT,
    )
    status = execution_evidence_gate_status(config)
    dbmfe_slot = next(
        item for item in status["slots"] if item["slot_id"] == DBMFE_SLOT_ID
    )
    dbmfe_records = [
        item for item in retained_observations(config)
        if item.slot_id == DBMFE_SLOT_ID
    ]
    reason_counts = Counter(
        _public_reason(reason)
        for item in dbmfe_records
        if item.status == "invalid"
        for reason in item.reasons
    )
    if dbmfe_slot["gate_satisfied"]:
        gate_status = "FULL_GATE_SATISFIED"
    elif dbmfe_slot["provisional_research_sufficiency_satisfied"]:
        gate_status = "PROVISIONAL_RESEARCH_SUFFICIENCY_SATISFIED_ONLY"
    else:
        gate_status = "NOT_SATISFIED"
    slots = [{
        "slot_id": dbmfe_slot["slot_id"],
        "eligible_observations": dbmfe_slot["eligible_observations"],
        "complete_regular_sessions": dbmfe_slot["complete_regular_sessions"],
        "calendar_day_span": dbmfe_slot["calendar_day_span"],
        "remaining_provisional_research_regular_sessions": (
            dbmfe_slot["remaining_provisional_research_regular_sessions"]
        ),
        "remaining_provisional_research_calendar_days": (
            dbmfe_slot["remaining_provisional_research_calendar_days"]
        ),
        "remaining_regular_sessions": dbmfe_slot["remaining_regular_sessions"],
        "remaining_calendar_days": dbmfe_slot["remaining_calendar_days"],
        "provisional_research_sufficiency_satisfied": (
            dbmfe_slot["provisional_research_sufficiency_satisfied"]
        ),
        "gate_satisfied": dbmfe_slot["gate_satisfied"],
    }]
    return {
        "execution_gate_status": gate_status,
        "eligible_observations": sum(
            item.status == "eligible" for item in dbmfe_records
        ),
        "invalid_observations": sum(
            item.status == "invalid" for item in dbmfe_records
        ),
        "all_enabled_slots_provisional_research_sufficiency_satisfied": (
            dbmfe_slot["provisional_research_sufficiency_satisfied"]
        ),
        "all_enabled_slots_gate_satisfied": dbmfe_slot["gate_satisfied"],
        "slot_statuses": slots,
        "invalid_reason_counts_public": dict(sorted(reason_counts.items())),
    }


def build_artifact() -> dict[str, Any]:
    schedule = _load_json(EXECUTION_EVIDENCE_SCHEDULE_PATH)
    nav_snapshot = _load_json(NAV_SNAPSHOT_PATH)
    scheduler_receipt = _load_json(GUARDED_SCHEDULER_RECEIPT_PATH)
    roster_matches = [
        item for item in schedule["roster"]
        if item["instrument_id"] == "managed-futures-imgp-r-eur"
    ]
    if len(roster_matches) != 1:
        raise ValueError("DBMFE execution roster row not unique")
    roster = dict(roster_matches[0])
    roster["venue_caveat"] = (
        "IBKR uses SBF as the primary exchange for the Euronext Paris DBMFE listing; "
        "this is retained as an execution-evidence routing caveat, not a product-selection claim."
    )

    _document_binding("dbmfe_product_page_issuer_html")
    nav = nav_snapshot["nav_fact"]
    nav_source = nav_snapshot["source_retrieval"]["private_archive"]
    if nav_snapshot["status"] != "dbmfe_official_nav_snapshot_bound_no_selection":
        raise ValueError("DBMFE NAV snapshot is not bound")
    if nav["instrument_id"] != "managed-futures-imgp-r-eur" or nav["isin"] != "LU2951555403":
        raise ValueError("DBMFE NAV snapshot identity mismatch")
    nav_archive = REPO_ROOT / nav_source["path"]
    if _sha256(nav_archive) != nav_source["sha256"]:
        raise ValueError("DBMFE NAV snapshot private archive hash mismatch")
    if scheduler_receipt["controls"]["orders_authorized"] is not False:
        raise ValueError("guarded scheduler receipt unexpectedly authorizes orders")

    return {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": dict(policy.AUTHORITY),
        "policy": dict(policy.POLICY),
        "input_references": {
            "currency_policy_decision_memo": _file_reference(
                CURRENCY_POLICY_MEMO_PATH,
                "owner currency-policy decision request; DBMFE remains unselected",
            ),
            "dbmfe_identity_reconciliation": _file_reference(
                IDENTITY_RECONCILIATION_PATH,
                "DBMFE identity reconciliation with SBF/XPAR venue caveat",
            ),
            "official_document_binding": _file_reference(
                DOCUMENT_BINDING_PATH,
                "official issuer and exchange document byte binding",
            ),
            "execution_evidence_schedule": _file_reference(
                EXECUTION_EVIDENCE_SCHEDULE_PATH,
                "DBMFE read-only quote/depth evidence schedule",
            ),
            "fund_market_data_registry": _file_reference(
                MARKET_REGISTRY_PATH,
                "owner-accepted fund market-data registry with DBMFE contract row",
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
            "dbmfe_nav_snapshot": _file_reference(
                NAV_SNAPSHOT_PATH,
                "current official DBMFE NAV snapshot and parser receipt",
            ),
            "guarded_scheduler_run_receipt": _file_reference(
                GUARDED_SCHEDULER_RECEIPT_PATH,
                "latest DBMFE guarded scheduler run receipt with no due slots collected",
            ),
        },
        "dbmfe_roster_binding": roster,
        "current_evidence_status": _current_status(EXECUTION_EVIDENCE_SCHEDULE_PATH),
        "nav_source_probe": {
            "source_status": "ISSUER_SNAPSHOT_CONTAINS_NAV_FIELD",
            "source_document_id": "dbmfe_product_page_issuer_html",
            "source_archive_sha256": nav_source["sha256"],
            "nav_currency": nav["nav_currency"],
            "nav_value": nav["nav_value"],
            "nav_as_of_date": nav["nav_as_of_date"],
            "sealed_daily_nav_collector_exists": True,
            "use_status": "HASH_BOUND_NAV_FACT_AVAILABLE_NOT_NAV_DEVIATION_GATE_EVIDENCE",
        },
        "measurement_protocol": {
            "quote_depth_evidence": {
                "collector": "run_scheduled_ibkr_execution_evidence.py",
                "venue_scope": "PRIMARY",
                "sample_labels": ["session_25", "session_50", "session_75"],
                "maximum_target_deviation_seconds": 300,
                "depth_rows": roster["depth_rows"],
                "private_storage_only": True,
                "no_backfill": True,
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
                "currency_rule": (
                    "NAV and quote must both be EUR; if an official NAV source is not EUR, "
                    "the accepted FX policy must bind the conversion before use."
                ),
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
                "locked/crossed or one-sided quote retained as clean evidence",
                "quote/depth top-of-book mismatch retained as clean evidence",
                "NAV source missing, stale, unhashable or currency-unreconciled",
                "raw private observation rows published into public docs",
            ],
        },
        "guardrails": {
            "allowed_requests": [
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
            "runtime_attestation": (
                "Each live run must carry a current within-24-hours read-only Gateway "
                "attestation with the same owner evidence reference/hash."
            ),
            "publication_boundary": (
                "Public artifacts may publish counts, hashes, NAV facts and summary statistics; "
                "raw IBKR observations remain private."
            ),
            "selection_boundary": (
                "Passing this plan or collecting evidence cannot select DBMFE while currency, "
                "tax, final execution/NAV-deviation and pilot gates remain open."
            ),
        },
        "interpretation": {
            "result_label": "EXECUTION_NAV_DEVIATION_PLAN_ONLY_NOT_PRODUCT_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "DBMFE is already on a read-only primary-venue execution-evidence schedule.",
                "Current retained execution evidence does not satisfy provisional or full sufficiency.",
                "The official NAV snapshot collector/parser is implemented and one current NAV fact is hash-bound.",
                "Quote/depth evidence measures executable friction; it is not fill evidence unless a later owner-authorized pilot creates real fill records.",
            ],
            "remaining_blockers": [
                "Collect paired DBMFE quote/depth observations in pre-registered windows.",
                "Collect at least five complete regular sessions over at least seven calendar days for provisional research sufficiency.",
                "Collect twenty complete regular sessions over at least thirty calendar days for the full execution evidence gate.",
                "Resolve owner currency-policy decision and Dutch tax evidence before any exact-selection update.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "schedule_controls_bound": True,
            "dbmfe_primary_roster_bound": True,
            "official_nav_field_probed": True,
            "daily_nav_collector_sealed": True,
            "private_raw_observations_published": False,
            "performance_or_return_inputs_used": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Run the read-only scheduler during the remaining pre-registered DBMFE windows; missed windows must not be backfilled.",
            "Pair eligible quote/depth observations with official NAV snapshots dated within the staleness rule.",
            "Build an execution/NAV-deviation review once provisional sufficiency is reached.",
            "Keep exact selection, admission, allocation, orders and trades closed until separate gates pass.",
        ],
    }


def write_markdown(artifact: Mapping[str, Any], path: pathlib.Path) -> None:
    status = artifact["current_evidence_status"]
    slot = status["slot_statuses"][0]
    nav = artifact["nav_source_probe"]
    lines = [
        "# V22 Layer 1 Rank 3 DBMFE Execution/NAV-Deviation Plan",
        "",
        f"Generated: {artifact['generated_at']}",
        "",
        "## Status",
        "",
        f"- Execution gate: {status['execution_gate_status']}",
        f"- Eligible observations: {status['eligible_observations']}",
        f"- Invalid observations: {status['invalid_observations']}",
        f"- Complete regular sessions: {slot['complete_regular_sessions']}",
        f"- Remaining provisional sessions/days: {slot['remaining_provisional_research_regular_sessions']} / {slot['remaining_provisional_research_calendar_days']}",
        f"- Remaining full sessions/days: {slot['remaining_regular_sessions']} / {slot['remaining_calendar_days']}",
        "",
        "## NAV Probe",
        "",
        f"- Issuer NAV field found: {nav['nav_currency']} {nav['nav_value']} as of {nav['nav_as_of_date']}",
        "- Use status: hash-bound NAV fact available, not NAV-deviation gate evidence",
        "- Daily NAV collector sealed: True",
        "",
        "## Measurement",
        "",
        "- Quote/depth: PRIMARY venue, session_25/session_50/session_75, 5-minute tolerance, no backfill.",
        "- NAV deviation: compare executable mid to official EUR NAV per share after a sealed daily NAV collector exists.",
        "- Review bands are pre-registered diagnostics, not selection thresholds.",
        "",
        "## Boundary",
        "",
        "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in artifact["next_actions"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build the V22 Rank 3 DBMFE execution/NAV-deviation plan"
    )
    parser.add_argument("--json-output", type=pathlib.Path, default=OUTPUT_JSON_PATH)
    parser.add_argument("--md-output", type=pathlib.Path, default=OUTPUT_MD_PATH)
    args = parser.parse_args()

    artifact = build_artifact()
    issues = policy.validate_execution_nav_deviation_plan(artifact)
    if issues:
        raise RuntimeError(f"invalid artifact: {issues}")
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_markdown(artifact, args.md_output)
    print(json.dumps(policy.summarize_execution_nav_deviation_plan(args.json_output), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
