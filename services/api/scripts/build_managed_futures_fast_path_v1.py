#!/usr/bin/env python3
"""Build the managed-futures acceleration inventory without ranking returns."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.managed_futures_fast_path_v1 import fast_path_disposition, live_history_fitness


OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PUBLIC = ROOT / "docs/fund/managed-futures-fast-path-result-v1-2026-08-22.json"
PRIOR = ROOT / "docs/fund/canonical-strategic-managed-futures-matched-risk-comparison-v1-public-receipt-2026-08-11.json"
GATES = ROOT / "docs/fund/v22-layer1-rank3-managed-futures-gate-state-refresh-v1-2026-08-20.json"
AQR = OWNER / "managed-futures-fast-path-v1/sources/aqr-tsmom-monthly.xlsx"
MECHANISM_RESULT = ROOT / "docs/fund/managed-futures-mechanism-falsification-result-v1-2026-08-22.json"
HISTORIES = {
    "DBMFE": OWNER / "market-data/managed-futures-imgp-r-eur-adjusted_last.csv",
    "MFEH": OWNER / "market-data/managed-futures-imgp-mfeh-adjusted_last.csv",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def history(path: Path) -> dict[str, object]:
    rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
    dates = [date.fromisoformat(row["date"][:4] + "-" + row["date"][4:6] + "-" + row["date"][6:]) for row in rows]
    span = (max(dates) - min(dates)).days if dates else 0
    return {
        "rows": len(rows),
        "first_date": min(dates).isoformat() if dates else None,
        "last_date": max(dates).isoformat() if dates else None,
        "calendar_days": span,
        "history_fitness": live_history_fitness(len(rows), span),
        "sha256": digest(path),
    }


def main() -> int:
    prior = json.loads(PRIOR.read_text(encoding="utf-8"))
    gates = json.loads(GATES.read_text(encoding="utf-8"))
    applications = {item["symbol"]: item for item in gates["applications"]}
    products = []
    for symbol, path in HISTORIES.items():
        products.append({
            "symbol": symbol,
            "isin": applications[symbol]["isin"],
            "gate_status": applications[symbol]["overall_status"],
            "blocking_open_gates": applications[symbol]["blocking_open_gates"],
            **history(path),
        })
    products.append({
        "symbol": "FOLOW",
        "isin": "LU3307218399",
        "gate_status": "DIRECT_EVIDENCE_PACK_OPEN",
        "blocking_open_gates": ["methodology", "full_documents", "account_eligibility", "execution_liquidity", "live_history"],
        "rows": 0,
        "history_fitness": "NO_BOUND_LOCAL_LIVE_HISTORY",
    })
    sources = [
        {
            "source_id": "AQR_TSMOM_ORIGINAL",
            "role": "transparent academic mechanism reconstruction, not product returns",
            "coverage": "updated monthly all-asset factor 1985-2026; original paper covered 58 futures and forwards",
            "url": "https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Original-Paper-Data",
            "access": "PUBLIC_VALUES_ACQUIRED_BOUND_AND_ONE_SHOT_TEST_COMPLETE",
            "sha256": digest(AQR),
        },
        {
            "source_id": "SG_TREND_INDEX",
            "role": "net-of-manager-fee trend-follower outcome benchmark",
            "coverage": "daily index, inception 2000; current values/history access to be bound",
            "url": "https://wholesale.banking.societegenerale.com/fileadmin/indices_feeds/SG_Trend_Index_Methodology.pdf",
            "access": "OFFICIAL_METHODOLOGY_REVIEW_COMPLETE_VALUE_ACCESS_PENDING",
        },
        {
            "source_id": "BARCLAY_CTA_INDEX",
            "role": "broad CTA manager-outcome robustness comparator",
            "coverage": "monthly history available through provider report/subscription",
            "url": "https://portal.barclayhedge.com/cgi-bin/indices/displayCtaIndex.cgi?indexCat=Barclay-CTA-Indices&indexName=Barclay-CTA-Index",
            "access": "OFFICIAL_SOURCE_REVIEW_COMPLETE_HISTORY_ENTITLEMENT_PENDING",
        },
    ]
    prior_passed = bool(prior["completion_summary"] and prior["mechanism_evidence"]["balanced_gate"] and prior["mechanism_evidence"]["frontier_breadth_gate"])
    mechanism = json.loads(MECHANISM_RESULT.read_text(encoding="utf-8"))
    disposition = fast_path_disposition(prior_mechanism_gate_passed=prior_passed, products=products, independent_mechanism_sources=len(sources))
    disposition["aqr_diversification_mechanism_supported"] = mechanism["gates"]["diversification_mechanism_supported"]
    disposition["higher_return_frontier_shift_established"] = mechanism["gates"]["higher_return_frontier_shift_established"]
    disposition["recommended_action"] = "EXPEDITE_PARALLEL_PRODUCT_DILIGENCE_WITH_ZERO_DEPLOYABLE_WEIGHT"
    payload = {
        "artifact": "managed_futures_fast_path_result_v1",
        "as_of_date": "2026-08-22",
        "status": "AQR_MECHANISM_COMPLETE_PRODUCT_AND_EXTERNAL_ROBUSTNESS_EVIDENCE_PENDING",
        "prior_strict_test": {
            "balanced_gate": prior["mechanism_evidence"]["balanced_gate"],
            "frontier_breadth_gate": prior["mechanism_evidence"]["frontier_breadth_gate"],
            "sensitivity_veto": prior["mechanism_evidence"]["sensitivity_veto"],
            "conclusion": "The existing direct-futures test did not establish mechanism priority; product diligence cannot inherit an edge.",
        },
        "products": products,
        "independent_source_review": sources,
        "disposition": disposition,
        "parallel_sequence": [
            "Preserve the completed AQR mechanism result as defensive-diversifier evidence; do not represent it as product performance or a higher-return frontier shift.",
            "Obtain SG Trend Index history if personal-research access permits; use it as manager-outcome robustness, not a product backfill.",
            "Price the smallest Barclay CTA history entitlement only if SG history is unavailable or insufficient.",
            "Continue DBMFE, MFEH and BNP read-only execution evidence in parallel.",
            "Request complete BNPXCTUC rules and current BNP governing supplement once.",
            "Resolve owner-account eligibility without an order and keep tax ranking deferred until a product survives pre-tax utility.",
        ],
        "cannot_accelerate": [
            "five and twenty genuine eligible market sessions",
            "BNP live tracking and drawdown history after its 2026 launch",
            "mature forward evidence",
        ],
        "source_bindings": {"prior_test": digest(PRIOR), "gate_state": digest(GATES), "aqr_workbook": digest(AQR), "mechanism_result": digest(MECHANISM_RESULT)},
        "authority": {"research_only": True, "return_ranking": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
