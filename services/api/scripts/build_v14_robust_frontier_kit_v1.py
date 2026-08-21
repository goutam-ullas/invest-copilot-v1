#!/usr/bin/env python3
"""Integrate V14's separated evidence layers without blending their authority."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.robust_frontier_integration_v14 import POINTS, stress_span, validate_point_set, weighted_return  # noqa: E402


SOURCES = {
    "structural": ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json",
    "external": ROOT / "docs/fund/v14-external-cma-ensemble-v1-2026-08-21.json",
    "modern_review": ROOT / "docs/fund/v14-l1-terminal-disposition-v1-2026-08-21.md",
    "stress": ROOT / "docs/fund/v14-l3-deep-tail-transport-result-v1-2026-08-21.json",
    "adaptive": ROOT / "docs/fund/v14-l4-terminal-disposition-v1-2026-08-21.md",
    "d3_provisional": API / ".fund-account-truth/pilot_project_owner_personal_fund/execution-evidence/d3-provisional-status-latest.json",
    "d3_full": API / ".fund-account-truth/pilot_project_owner_personal_fund/execution-evidence/d3-full-status-latest.json",
    "d7_preview": ROOT / "docs/fund/strategic-d7-directional-preview-v1-2026-08-20.json",
}
JSON_OUT = ROOT / "docs/fund/v14-robust-frontier-kit-v1-2026-08-21.json"
MEMO_OUT = ROOT / "docs/fund/v14-robust-frontier-kit-v1-2026-08-21.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    missing = [name for name, path in SOURCES.items() if not path.is_file()]
    if missing:
        raise ValueError(f"integration sources missing: {missing}")
    structural = json.loads(SOURCES["structural"].read_text())
    external = json.loads(SOURCES["external"].read_text())
    stress = json.loads(SOURCES["stress"].read_text())
    provisional = json.loads(SOURCES["d3_provisional"].read_text())
    full = json.loads(SOURCES["d3_full"].read_text())
    validate_point_set(structural["points"])
    jpm = {
        row["target_sleeve"]: float(row["return_value"])
        for row in external["observations"] if row["provider"] == "JPMorgan_2026_EUR"
    }
    if len(jpm) != 6:
        raise ValueError("complete JPMorgan sleeve reference is unavailable")
    points = {}
    for point in POINTS:
        source = structural["points"][point]
        weights = {key: float(value) for key, value in source["weights"].items()}
        episodes = {
            episode: stress_span(item["points"][point])
            for episode, item in stress["complete_episodes"].items()
        }
        points[point] = {
            "weights": weights,
            "structural_nominal_range": {
                **source["nominal_annual_return"], "claim_label": "STRUCTURAL_RANGE",
                "status": "PROVISIONAL_EQUITY_FORMULA_DEMOTED_BOND_CASH_ANCHORS_SUPPORTED",
            },
            "jpmorgan_2026_nominal_reference": {
                "value": weighted_return(weights, jpm),
                "claim_label": "SOURCE_SPECIFIC_MODEL_REFERENCE",
                "horizon": "10_to_15_years", "as_of_date": "2025-09-30",
            },
            "modern_risk_evidence": {
                "claim_label": "DESCRIPTIVE_ONLY_NOT_CALIBRATED",
                "status": "L1_CALIBRATION_REJECTED",
            },
            "stress_scenarios": {
                episode: {**values, "claim_label": "HISTORICAL_PROXY_STRESS_SCENARIO_SET", "actual_linker_outcomes_may_fall_outside_scenarios": True}
                for episode, values in episodes.items()
            },
            "adaptive_policy": "RETIRED_STATIC_BAND_REBALANCING_REMAINS",
            "transition_cost": "PENDING_D3",
            "provisional_tax": "SEPARATE_PENDING_FINAL_OWNER_IMPLEMENTATION_MEASUREMENT",
        }
    d3_summary = {
        "provisional_all_listings_satisfied": bool(provisional["all_enabled_slots_satisfied"]),
        "full_all_listings_satisfied": bool(full["all_enabled_slots_satisfied"]),
        "slots": [
            {"slot_id": row["slot_id"], "eligible_observations": row["eligible_observations"], "complete_sessions": row["complete_sessions"]}
            for row in provisional["slots"]
        ],
    }
    blockers = [
        "D3 five-session provisional gate incomplete on every listing",
        "D3 twenty-session/thirty-day full gate incomplete",
        "commodities EXXY primary slot has zero eligible observations and zero complete sessions",
        "D7 remains a directional preview rather than admitted after-cost monthly measurement package",
        "transition-cost and provisional-tax columns are not final",
    ]
    result = {
        "schema_version": "1.0", "artifact": "v14_robust_frontier_kit_v1",
        "status": "RESEARCH_INTEGRATION_COMPLETE_OWNER_DECISION_NOT_READY",
        "points": points, "d3_status": d3_summary,
        "d7_status": "DIRECTIONAL_PREVIEW_ONLY",
        "robust_conclusions": [
            "No calibrated forecast or tactical regime edge is admitted.",
            "Static anchors plus ordinary band rebalancing remain the policy default.",
            "Higher-risk points have higher structural and JPMorgan source-specific nominal references, but materially deeper stagflation and positive-correlation scenario losses.",
            "The 1994 proxy stress is worse at the low-risk end, preserving the finding that low volatility does not eliminate inflation/rate risk.",
            "External-model values and historical stress values remain separate evidence layers and are not probability-weighted together.",
        ],
        "decision_ready": False, "blockers": blockers,
        "bindings": {name: sha(path) for name, path in SOURCES.items()},
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    JSON_OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    lines = [
        "# V14 Robust Seven-Point Frontier Kit v1", "",
        "**Status: research integration complete; owner risk-point decision is not ready.**", "",
        "| Point | Equity / bonds / linkers / gold / commodities / cash | Structural nominal range | JPM 10-15y reference | 1973-74 real stress | Positive-correlation real stress |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for point in POINTS:
        item = points[point]
        w = item["weights"]
        composition = "/".join(f"{w[key]:.0%}" for key in ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash"))
        s = item["structural_nominal_range"]
        stag = item["stress_scenarios"]["STAGFLATION_1973_74"]
        corr = item["stress_scenarios"]["POSITIVE_CORRELATION_WORST_3Y"]
        lines.append(
            f"| {point} | {composition} | {s['pessimistic']:.1%} to {s['optimistic']:.1%} | "
            f"{item['jpmorgan_2026_nominal_reference']['value']:.1%} | {stag['minimum']:.1%} to {stag['maximum']:.1%} | {corr['minimum']:.1%} to {corr['maximum']:.1%} |"
        )
    lines += ["", "## What Is Robust", ""] + [f"- {item}" for item in result["robust_conclusions"]]
    lines += ["", "## Remaining Blockers", ""] + [f"- {item}" for item in blockers]
    lines += ["", "No selection, allocation, deployment, orders, or trades are authorized.", ""]
    MEMO_OUT.write_text("\n".join(lines))
    print(json.dumps({"status": result["status"], "result_sha256": sha(JSON_OUT), "d3": d3_summary}, sort_keys=True))


if __name__ == "__main__":
    main()
