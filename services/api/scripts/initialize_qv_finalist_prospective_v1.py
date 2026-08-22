#!/usr/bin/env python3
"""Initialize the QV finalist implementation-cost and paper-evidence program."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PUBLIC = ROOT / "docs/fund/qv-finalist-implementation-prospective-initialization-v1-2026-08-22.json"
PRIVATE_ROOT = OWNER / "qv-finalist-prospective-v1"
DECLARATION = PRIVATE_ROOT / "declaration.json"
LEDGER = PRIVATE_ROOT / "observations.jsonl"
HISTORY_RESULT = ROOT / "docs/fund/qv-r10-r14-history-forward-stress-result-v1-2026-08-22.json"
CURRENT_RECEIPT = ROOT / "docs/fund/qv-direct-index-current-candidate-receipt-v1-2026-08-22.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def main() -> int:
    from app.fund_policy.qv_finalist_prospective_v1 import finalist_matrix, initial_entry_cost_plan

    if PUBLIC.exists() or DECLARATION.exists() or LEDGER.exists():
        raise FileExistsError("QV finalist prospective program is already initialized")
    current = json.loads(CURRENT_RECEIPT.read_text(encoding="utf-8"))
    maximum = float(current["weight_summary"]["maximum"])
    matrix = finalist_matrix()
    reference_nav = 307_000.0
    for row in matrix:
        row["reference_nav_cost_plan"] = initial_entry_cost_plan(
            portfolio_nav_eur=reference_nav,
            qv_weight_of_nav=float(row["qv_weight_of_nav"]),
            maximum_qv_name_weight=maximum,
        )
        if row["qv_comparator"]:
            row["research_role"] = "POINT_COMPARATOR"
        elif row["qv_boundary_only"]:
            row["research_role"] = "HISTORICAL_MAX_SHARPE_BOUNDARY"
        else:
            row["research_role"] = "REGIME_ROBUSTNESS_FINALIST"

    declaration = {
        "artifact": "qv_finalist_prospective_declaration_v1",
        "frozen_at": "2026-08-22",
        "first_eligible_session": "2026-08-24",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "configurations": matrix,
        "prospective_clock": {
            "target_commitment": "before_the_first_eligible_US_session_and_before_each_quarterly_successor_period",
            "mark_source_priority": ["owner_neon_EOD_total_return", "read_only_IBKR_close_or_midpoint"],
            "backfill": False,
            "retry_failed_session_as_same_session": False,
            "daily_marks": True,
            "monthly_scoreboard": True,
            "preliminary_review_months": 12,
            "decision_grade_target_months": 36,
        },
        "comparators": {
            "within_point": "same_R_point_Q00",
            "qv_active": "PIT_eligible_US_cap_weighted_market",
            "global_equity_context": "SPYI_EUR_total_return",
        },
        "implementation_cost": {
            "reference_nav_eur": reference_nav,
            "reference_nav_is_planning_sensitivity_not_current_account_truth": True,
            "commission_assumption": "200_orders_times_USD_0_35_divided_by_1_17_USD_per_EUR",
            "spread_assumption_bps": 5.0,
            "exact_next_step": "resolve_200_IBKR_contracts_fractional_eligibility_and_read_only_spreads_then_reprice_from_current_signed_snapshot",
        },
        "authority": {"research_only": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PRIVATE_ROOT.mkdir(parents=True, mode=0o700, exist_ok=False)
    DECLARATION.write_bytes(canonical(declaration))
    LEDGER.write_bytes(b"")
    payload = {
        "artifact": "qv_finalist_implementation_prospective_initialization_v1",
        "as_of_date": "2026-08-22",
        "status": "INITIALIZED_AWAITING_FIRST_ELIGIBLE_SESSION_AND_EXACT_COST_INPUTS",
        "configuration_count": len(matrix),
        "retained_points": ["R10", "R12", "R14"],
        "retained_qv_doses_of_equity": [0, 0.10, 0.20, 0.30, 0.50],
        "excluded_interpolation_doses": [0.05, 0.15],
        "first_eligible_session": "2026-08-24",
        "implementation_cost_status": "REFERENCE_NAV_MODEL_COMPLETE_EXACT_200_NAME_READ_ONLY_QUOTES_PENDING",
        "prospective_status": "DECLARATION_FROZEN_LEDGER_EMPTY",
        "private_declaration_sha256": sha256(DECLARATION),
        "private_empty_ledger_sha256": sha256(LEDGER),
        "source_bindings": {
            str(HISTORY_RESULT.relative_to(ROOT)): sha256(HISTORY_RESULT),
            str(CURRENT_RECEIPT.relative_to(ROOT)): sha256(CURRENT_RECEIPT),
        },
        "authority": {"research_only": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
