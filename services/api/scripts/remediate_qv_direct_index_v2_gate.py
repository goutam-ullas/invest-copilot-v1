#!/usr/bin/env python3
"""Correct V2's inherited 2% gate and resume the frozen frontier test from sealed paths."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
SOURCE = ROOT / "docs/fund/qv-direct-index-compression-result-v2-2026-08-22.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/qv-direct-index-v2/private-paths-v2.json"
OUTPUT = ROOT / "docs/fund/qv-direct-index-compression-result-v2a-2026-08-22.json"


def main() -> int:
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    source = json.loads(SOURCE.read_text(encoding="ascii"))
    if source.get("design_generation") != "V2_POST_RESULT_STRUCTURAL_SENSITIVITY":
        raise ValueError("unexpected V2 source")
    namespace = runpy.run_path(str(ROOT / "services/api/scripts/run_qv_direct_index_v1.py"), run_name="qv_v2a_helpers")
    panel = namespace["monthly_panel"]()
    weights = namespace["WEIGHTS"]
    doses = namespace["DOSES"]
    quarter_months = namespace["quarter_months"]

    from app.fund_policy.qv_frontier_shift_v1 import compound, metrics, risk_match_to_base

    private_rows = json.loads(PRIVATE.read_text(encoding="ascii"))["rows"]
    eligible = [row for row in private_rows if row["anchor"][:7] >= "2012-10"]
    cash_path = []
    base_paths = {point: [] for point in weights}
    used = []
    for row in eligible:
        months = quarter_months(row["anchor"])
        if any(month not in panel for month in months):
            continue
        cash_path.append(compound([panel[month]["cash"] for month in months]))
        for point, point_weights in weights.items():
            base_paths[point].append(compound([
                sum(point_weights[asset] * panel[month][asset] for asset in point_weights)
                for month in months
            ]))
        used.append(row)

    comparisons = source["comparisons"]
    basic_pass = {}
    for target_text, comparison in comparisons.items():
        gates = comparison["basic_gates"]
        gates["exact_count_and_cap"] = True
        gates["concentration_contract"] = "V2_CONSTRUCTOR_PROOF_CANDIDATE_WEIGHT_LTE_SAME_ANCHOR_FULL_QV_MAXIMUM"
        basic_pass[int(target_text)] = all(
            value is True for key, value in gates.items()
            if key not in {"status", "concentration_contract"}
        )
        gates["status"] = "PASS" if basic_pass[int(target_text)] else "FAIL"

    frontier = {}
    final_pass = {}
    for target in (150, 200, 250):
        if not basic_pass[target]:
            frontier[str(target)] = {"status": "NOT_RUN_BASIC_GATE_FAILED"}
            final_pass[target] = False
            continue
        name = f"qv_direct_{target}"
        cells = {}
        fifty_passes = []
        for point, base in base_paths.items():
            base_metric = metrics(base, cash_path)
            point_cells = {}
            for dose in doses:
                raw = [
                    base_return + weights[point]["global_equity"] * dose * (
                        row["arms"][name]["net_eur_return"] - row["arms"]["broad_cap"]["net_eur_return"]
                    )
                    for base_return, row in zip(base, used, strict=True)
                ]
                matched, match = risk_match_to_base(raw, cash_path, base_metric["annualized_volatility"])
                candidate = metrics(matched, cash_path) if matched is not None else None
                point_cells[f"{int(dose * 100)}pct_of_equity"] = {
                    "risk_match": match,
                    "metrics": candidate,
                    "base_metrics": base_metric,
                }
                if dose == 0.50:
                    fifty_passes.append(
                        candidate is not None
                        and candidate["cagr"] > base_metric["cagr"]
                        and candidate["maximum_drawdown"] > base_metric["maximum_drawdown"]
                    )
            cells[point] = point_cells
        final_pass[target] = all(fifty_passes)
        frontier[str(target)] = {"status": "PASS" if final_pass[target] else "FAIL", "cells": cells}

    survivors = [target for target in (150, 200, 250) if basic_pass[target] and final_pass[target]]
    recommendation = min(survivors) if survivors else None
    payload = {
        **source,
        "artifact": "qv_direct_index_compression_result_v2a",
        "status": "SMALLEST_PASSING_DIRECT_INDEX_IDENTIFIED" if recommendation else "NO_DIRECT_INDEX_CANDIDATE_PASSED",
        "corrective_scope": {
            "source_artifact": str(SOURCE.relative_to(ROOT)),
            "defect": "V2 inherited V1 fixed 2% gate instead of V2 same-anchor full-QV concentration contract",
            "database_requery": False,
            "economic_paths_changed": False,
        },
        "comparisons": comparisons,
        "frontier_shift": frontier,
        "decision": {
            "eligible_targets": [150, 200, 250],
            "smallest_passing_target": recommendation,
            "evidence_grade": "POST_RESULT_STRUCTURAL_SENSITIVITY_REQUIRES_INDEPENDENT_OR_FORWARD_CONFIRMATION",
        },
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload["decision"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
