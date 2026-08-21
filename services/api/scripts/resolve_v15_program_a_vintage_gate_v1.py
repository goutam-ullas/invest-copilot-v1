#!/usr/bin/env python3
"""Publish the terminal feasibility disposition for V15 Program A v1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_program_a_vintage_feasibility_v1 import assess_frozen_gate  # noqa: E402


PREREG = ROOT / "docs/fund/v15-program-a-preregistration-v1-2026-08-21.md"
AVAILABILITY = ROOT / "docs/fund/v15-program-a-origin-availability-v1-2026-08-21.json"
F9_RESULT = ROOT / "docs/fund/f9-historical-future-blind-result-v1-2026-08-21.json"
F9_REVIEW = ROOT / "docs/fund/f9-independent-adversarial-review-v1-2026-08-21.md"
OUT_JSON = ROOT / "docs/fund/v15-program-a-vintage-gate-terminal-resolution-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/v15-program-a-vintage-gate-terminal-resolution-v1-2026-08-21.md"

LINEAGES = {
    "global_equity": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-lineage.json",
    "nominal_bonds": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/nominal-government-bonds-ishares-core-eur-lineage.json",
    "inflation_linked_bonds": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/inflation-bonds-ishares-eur-linked-lineage.json",
    "gold": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/gold-ishares-physical-gold-etc-lineage.json",
    "broad_commodities": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/commodities-ishares-diversified-swap-de-lineage.json",
    "cash": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/cash-xtrackers-eur-overnight-1c-lineage.json",
}

ORIGINS = (2002, 2007, 2012, 2017, 2022)
EXACT_HISTORY_FIRST_DATES = {
    "global_equity": "2011-05-16",
    "nominal_bonds": "2009-04-17",
    "inflation_linked_bonds": "2005-11-18",
    "gold": "2011-04-08",
    "broad_commodities": "2007-08-07",
    "cash": "2007-05-25",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if OUT_JSON.exists() or OUT_MD.exists():
        raise RuntimeError("terminal Program A resolution already exists")
    observed_first_dates = {
        sleeve: str(json.loads(path.read_text())["first_date"])
        for sleeve, path in LINEAGES.items()
    }
    if observed_first_dates != EXACT_HISTORY_FIRST_DATES:
        raise RuntimeError("exact issuer-history first dates differ")
    assessment = assess_frozen_gate(ORIGINS, observed_first_dates)
    previous = json.loads(AVAILABILITY.read_text())
    if previous["assessment"]["ready_origin_count"] != 0:
        raise RuntimeError("predecessor availability state differs")
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_a_vintage_gate_terminal_resolution_v1",
        "status": "V1_FULL_HISTORICAL_COUNTERFACTUAL_RETIRED_STRUCTURALLY_INFEASIBLE",
        "bindings": {
            "preregistration": sha(PREREG),
            "availability": sha(AVAILABILITY),
            "f9_result": sha(F9_RESULT),
            "f9_review": sha(F9_REVIEW),
            **{f"issuer_lineage_{sleeve}": sha(path) for sleeve, path in LINEAGES.items()},
        },
        "exact_implementation_history_first_dates": EXACT_HISTORY_FIRST_DATES,
        "feasibility": assessment,
        "vintage_input_finding": {
            "full_2026_method_reconstructable_at_all_origins": False,
            "reasons": [
                "2002 and 2007 predate the jointly observable exact six-sleeve implementation",
                "several required equity payout valuation real-yield curve and commodity-carry inputs lack complete origin-vintage records",
                "substituting reconstructed modern data would violate the frozen availability gate",
            ],
        },
        "power_finding": {
            "interpretation": "With five independent origins, even five wins out of five has a two-sided exact sign-test p-value of 0.0625; only large descriptive effects could be learned.",
            "frozen_gate_effect": "LIMITATION_ONLY_NOT_A_NEW_PASS_FAIL_THRESHOLD",
            "historical_admission_supported": False,
        },
        "terminal_disposition": {
            "v15_program_a_v1": "RETIRED_NO_HISTORICAL_EXECUTION",
            "historical_outcomes_opened": False,
            "proxy_rescue_permitted": False,
            "f9_discovery_evidence": "PRESERVED_MIXED_NOT_REGIME_STABLE",
            "static_frontier": "REMAINS_RESEARCH_DEFAULT_WITH_BAND_REBALANCING",
            "program_a_critical_path_blocker": "RESOLVED_BY_TERMINAL_RETIREMENT",
        },
        "successor_path": {
            "mode": "PROSPECTIVE_ONLY",
            "starting_origin": "2026-08-21",
            "snapshot_frequency": "quarterly",
            "score_horizons_months": [12, 24, 36],
            "policy_use_before_evidence": "NONE",
            "minimum_evidence_before_research_readmission": "at least two matured nonoverlapping 36-month origins plus calibrated 12-month and 24-month records",
            "existing_ledger": "docs/fund/f11-prospective-ledger/2026-08-21-v14-methodology-checkpoint-v1.json",
        },
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    OUT_MD.write_text("\n".join([
        "# V15 Program A Vintage Gate Terminal Resolution v1", "",
        "**Status:** the frozen full historical counterfactual is retired as structurally infeasible; the blocker is closed without opening outcomes.", "",
        "## Feasibility Proof", "",
        "The exact six-sleeve implementation becomes jointly observable only on 16 May 2011, when the last required exact history begins. The frozen 2002 and 2007 origins therefore cannot have exact successor outcomes. Replacing them with proxies would violate the frozen gate and repeat the already-consumed F9 discovery test.", "",
        "The five frozen origins also provide at most five independent observations. Even a perfect five wins out of five has a two-sided exact sign-test p-value of 0.0625, so the design cannot cross a conventional 5% nonparametric threshold. It could reveal only a large descriptive effect.", "",
        "## Disposition", "",
        "Program A v1 will not execute historically and will not be rescued with reconstructed modern inputs, replacement origins, or a reduced asset set. F9 remains the historical discovery result: average scores improved modestly, but the edge was mixed, under-dispersed, and present in only 38.5% of decade clusters.", "",
        "The static seven-point frontier with ordinary band rebalancing remains the research default. Program A moves to prospective-only quarterly snapshots using the existing append-only ledger, scored at 12, 24, and 36 months. No adaptive policy receives portfolio authority before new evidence matures.", "",
        "This terminal resolution removes Program A's impossible historical-data requirement from the D3/D7 owner-decision critical path. It does not create evidence for adaptation.", "",
        "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]))
    print(json.dumps({"status": payload["status"], "feasibility": assessment}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
