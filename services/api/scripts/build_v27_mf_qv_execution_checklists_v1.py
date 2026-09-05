#!/usr/bin/env python3
"""Build rerunnable V27 managed-futures and QV execution checklists."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.execution_evidence_schedule import load_execution_evidence_schedule
from app.fund_policy.strategic_d3_staged_evidence import staged_status


OWNER = "pilot_project_owner_personal_fund"
MF_SCHEDULE = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
MF_GATES = ROOT / "docs/fund/v22-layer1-rank3-managed-futures-gate-state-refresh-v1-2026-08-20.json"
MF_FITNESS = ROOT / "docs/fund/v22-layer1-rank3-managed-futures-intake-and-data-fitness-v1-2026-08-20.json"
QV_INIT = ROOT / "docs/fund/qv-finalist-implementation-prospective-initialization-v1-2026-08-22.json"
QV_TARGET = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/qv-direct-index-v2/current-200-stock-target-2026-08-22.json"
QV_LEDGER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/qv-finalist-prospective-v1/observations.jsonl"
OUTPUT = ROOT / "docs/fund/v27-mf-qv-execution-checklists-v1-2026-08-24.json"
MEMO = ROOT / "docs/fund/v27-mf-qv-execution-checklists-v1-2026-08-24.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    config = load_execution_evidence_schedule(
        MF_SCHEDULE, owner_profile_id=OWNER, repo_root=ROOT
    )
    mf_status = staged_status(config, stage="provisional")
    gates = json.loads(MF_GATES.read_text(encoding="utf-8"))
    fitness = json.loads(MF_FITNESS.read_text(encoding="utf-8"))
    qv_init = json.loads(QV_INIT.read_text(encoding="utf-8"))
    qv_target = json.loads(QV_TARGET.read_text(encoding="utf-8"))
    weights = list(qv_target["weights"].values())
    applications = {item["subject_id"]: item for item in gates["applications"]}
    data_fitness = {item["instrument_id"]: item for item in fitness["instrument_data_fitness"]}
    slots = {item["slot_id"].split("|")[0]: item for item in mf_status["slots"]}

    vehicles = []
    for candidate_id in ("managed-futures-imgp-r-eur", "managed-futures-imgp-mfeh"):
        app = applications[candidate_id]
        fit = data_fitness[candidate_id]
        slot = slots[candidate_id]
        vehicles.append({
            "candidate_id": candidate_id,
            "symbol": app["symbol"],
            "document_and_identity_gate": "COMPLETE_FOR_RESEARCH",
            "history_status": fit["fitness_status"],
            "history_rows": fit["adjusted_last_history"]["row_count"],
            "history_start": fit["adjusted_last_history"]["first_date"],
            "history_end": fit["adjusted_last_history"]["last_date"],
            "eligible_execution_observations": slot["eligible_observations"],
            "complete_sessions": slot["complete_sessions"],
            "invalid_prior_observations": slot["invalid_observations"],
            "provisional_sessions_required": slot["minimum_sessions"],
            "open_blockers": app["blocking_open_gates"],
            "next_action": "collect future valid primary-venue windows; do not backfill prior invalid observations",
            "status": "ACTIVE_TIME_GATED_NO_ELIGIBLE_EXECUTION_EVIDENCE",
        })

    ledger_lines = sum(1 for line in QV_LEDGER.read_text(encoding="utf-8").splitlines() if line.strip())
    payload = {
        "schema_version": "1.0",
        "artifact": "v27_mf_qv_execution_checklists_v1",
        "as_of_date": "2026-08-24",
        "status": "CHECKLISTS_INSTALLED_PRIMARY_TRACKS_OPERATIONALLY_OPEN",
        "managed_futures": {
            "vehicles": vehicles,
            "shared_completed": [
                "mechanism evidence supportive but not inherited by products",
                "exact DBMFE and MFEH identities bound",
                "documents and currency semantics complete for research",
                "read-only schedules enabled",
            ],
            "shared_pending": [
                "five complete sessions for provisional execution review",
                "twenty complete sessions for full execution baseline",
                "vehicle-specific net history and DB1-C dose test",
                "provisional tax remains separately reported and unresolved for product ranking",
            ],
            "next_due_event": "first valid future primary-venue session windows on or after 2026-08-24",
        },
        "qv": {
            "target_holdings": len(weights),
            "effective_holdings": 1.0 / sum(value * value for value in weights),
            "largest_weight": max(weights),
            "configurations": qv_init["configuration_count"],
            "prospective_ledger_observations": ledger_lines,
            "completed": [
                "200-stock target materialized and hash-bound",
                "Q0/Q10/Q20/Q30/Q50 by R10/R12/R14 declaration frozen",
                "reference-NAV planning sensitivity complete",
            ],
            "pending": [
                "resolve 200 exact IBKR contracts and fractional-share eligibility",
                "collect one signed read-only spread and price snapshot",
                "compute exact transition and recurring cost for fifteen configurations",
                "complete factor, sector, size and single-name exposure audit",
                "issue first prospective paper observation after a committed target and eligible session",
            ],
            "status": "READY_FOR_CONTRACT_COST_MAPPING_LEDGER_EMPTY",
        },
        "blockers": [
            "market sessions have not opened on 2026-08-24",
            "managed-futures prior observations remain invalid and cannot be backfilled",
            "QV has no exact 200-name contract/fractional map or paper observation",
        ],
        "source_bindings": {
            path.relative_to(ROOT).as_posix(): digest(path)
            for path in (MF_SCHEDULE, MF_GATES, MF_FITNESS, QV_INIT, QV_TARGET, QV_LEDGER)
        },
        "authority": {
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")

    lines = [
        "# V27 Managed-Futures And QV Execution Checklists V1",
        "",
        "**As of:** 2026-08-24  ",
        "**Authority:** research and read-only evidence only; no trades",
        "",
        "## Managed Futures",
        "",
        "| Vehicle | Documents/identity | Exact history | Eligible sessions | Invalid prior observations | Next gate |",
        "|---|---|---|---:|---:|---|",
    ]
    for item in vehicles:
        lines.append(
            f"| {item['symbol']} | Complete for research | {item['history_rows']} rows, "
            f"{item['history_start']} to {item['history_end']} | {item['complete_sessions']}/5 | "
            f"{item['invalid_prior_observations']} | Future valid read-only session |"
        )
    lines.extend([
        "",
        "## QV",
        "",
        f"- Frozen target: {payload['qv']['target_holdings']} names, but only "
        f"{payload['qv']['effective_holdings']:.1f} effective holdings.",
        f"- Largest target weight: {payload['qv']['largest_weight']:.1%}.",
        f"- Frozen configurations: {payload['qv']['configurations']}.",
        f"- Prospective observations: {payload['qv']['prospective_ledger_observations']}.",
        "- Immediate gate: exact IBKR contract/fractional map, then one signed read-only cost snapshot.",
        "",
        "Prior invalid observations are retained as evidence but never counted or backfilled. "
        "No checklist completion selects a vehicle, QV dose or risk point.",
        "",
    ])
    MEMO.write_text("\n".join(lines), encoding="ascii")
    print(json.dumps({"output": str(OUTPUT.relative_to(ROOT)), "sha256": digest(OUTPUT)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

