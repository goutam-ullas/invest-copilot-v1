#!/usr/bin/env python3
"""Build a compact, non-selecting R08-R14 owner evidence table."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
KIT = ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json"
FORWARD = ROOT / "docs/fund/f8-forward-frontier-decision-preview-v1-2026-08-20.json"
QV = ROOT / "docs/fund/qv-offline-operating-package-v1-2026-09-05.json"
OUT = ROOT / "docs/fund/d7-provisional-owner-table-v1-2026-09-05.json"
MEMO = ROOT / "docs/fund/d7-provisional-owner-table-v1-2026-09-05.md"
POINTS = ("R08", "R10", "R12", "R14")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def main() -> int:
    kit = json.loads(KIT.read_text(encoding="utf-8"))
    forward = json.loads(FORWARD.read_text(encoding="utf-8"))
    qv = json.loads(QV.read_text(encoding="utf-8"))
    kit_points = {item["point_id"]: item for item in kit["points"]}
    forward_points = {item["point_id"]: item for item in forward["points"]}
    rows = []
    for point_id in POINTS:
        history = kit_points[point_id]
        prospect = forward_points[point_id]
        modern = history["modern"]
        simulation = prospect["forward_structural_simulation"]
        century = prospect["global_century_clean_lagged"]
        rows.append({
            "point_id": point_id,
            "weights": prospect["weights"],
            "modern_2012_2026": {
                "nominal_cagr": modern["nominal_return"]["median"],
                "annualized_volatility": modern["annualized_volatility"]["median"],
                "maximum_drawdown": -modern["maximum_drawdown_magnitude"]["median"],
                "independent_ten_year_windows_maximum": 1,
            },
            "forward_ten_year_structural_range": {
                "nominal_annualized_p05": simulation["central_nominal"]["p05"],
                "nominal_annualized_p50": simulation["central_nominal"]["p50"],
                "nominal_annualized_p95": simulation["central_nominal"]["p95"],
                "maximum_drawdown_p50": simulation["central_maximum_drawdown"]["p50"],
                "assumption_dependent_not_forecast_skill": True,
            },
            "global_century_proxy": {
                "inflation_plus_3_clearance_10y": century["inflation_plus_3_clearance_10y"],
                "maximum_real_drawdown": century["maximum_real_drawdown"],
                "longest_real_underwater_years": century["longest_real_underwater_years"],
            },
            "named_12m_scenarios": {
                name: prospect["named_12m_scenarios_no_probabilities"][name]
                for name in (
                    "productivity_upside",
                    "stagflation_positive_stock_bond_correlation",
                    "liquidity_crisis",
                )
            },
            "provisional_entry_cost": prospect["provisional_entry_cost"],
            "selection_status": "NOT_SELECTED",
        })
    payload = {
        "artifact": "d7_provisional_owner_table_v1",
        "as_of": "2026-09-05",
        "status": "PROVISIONAL_RESEARCH_VIEW_NOT_DECISION_TRIGGER",
        "authority": {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")},
        "source_bindings": {"frontier_kit": digest(KIT), "forward_preview": digest(FORWARD), "qv_operating_package": digest(QV)},
        "evidence_boundaries": [
            "modern_history_contains_at_most_one_independent_complete_ten_year_window",
            "forward_ranges_are_structural_assumption_distributions_not_validated_prediction_skill",
            "global_century_results_use_reconstructed_asset_class_proxies_not_exact_instruments",
            "D3_costs_are_provisional_and_broad_commodities_are_missing_for_R08_to_R14",
            "tax_is_provisional_and_reported_separately",
        ],
        "qv_operating_boundary": {
            "effective_holdings": qv["concentration"]["effective_holdings"],
            "largest_weight": qv["concentration"]["largest_weight"],
            "top_ten_weight": qv["concentration"]["top_10_weight"],
            "factor_transport": qv["factor_attribution"],
            "research_range": "Q10-Q30; Q50 boundary only",
        },
        "points": rows,
        "remaining_before_decision": [
            "complete_D3_session_and_instrument_gate_including_EXXY",
            "attach_full_transition_tax_and_tracking_package",
            "run_precommitted_owner_risk_point_procedure_without_reopening_frontier",
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["result_sha256"] = hashlib.sha256(encoded).hexdigest()
    OUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    lines = [
        "# D7 Provisional Owner Table V1", "", "**As of:** 2026-09-05",
        "**Status:** provisional research view; no risk point selected", "",
        "Historical experience, structural forward ranges and century proxy stress are shown separately. The forward median is not an expected-return promise, and D3 costs remain incomplete because broad commodities/EXXY are missing.", "",
        "| Point | Equity / bonds / linkers / gold / commodities / cash | Modern CAGR | Modern vol | Modern max DD | Forward nominal p05 / p50 / p95 | Forward median DD | Century inflation+3 clearance (10y) | Provisional entry cost |", "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        weights = row["weights"]
        composition = "/".join(pct(weights[name], 0) for name in ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash"))
        modern = row["modern_2012_2026"]
        forecast = row["forward_ten_year_structural_range"]
        century_rate = row["global_century_proxy"]["inflation_plus_3_clearance_10y"]
        cost = row["provisional_entry_cost"]["basis_points"]["median"]
        lines.append(
            f"| {row['point_id']} | {composition} | {pct(modern['nominal_cagr'])} | {pct(modern['annualized_volatility'])} | {pct(modern['maximum_drawdown'])} | {pct(forecast['nominal_annualized_p05'])} / {pct(forecast['nominal_annualized_p50'])} / {pct(forecast['nominal_annualized_p95'])} | {pct(forecast['maximum_drawdown_p50'])} | {pct(century_rate['rate'])} ({pct(century_rate['bootstrap']['interval'][0])}-{pct(century_rate['bootstrap']['interval'][1])}) | {cost:.1f} bp* |"
        )
    lines += [
        "", "*Known-sleeve directional estimate only; not the completed D3 gate.*", "",
        "## Current Reading", "",
        "R08-R14 remains a trade-off region rather than a ranking. Forward central nominal medians cluster near 3.6%-4.0%, while modeled and historical loss depth rises with equity weight. Century hurdle intervals overlap heavily. The available evidence does not support choosing a point before D3 and the precommitted owner procedure are complete.", "",
        "QV remains a possible equity-sleeve challenger, not a portfolio point: the 200-name construction has only 18.5 effective holdings, a 13.2% largest weight and incomplete forward/cost evidence. Q10-Q30 continue in research; Q50 is a boundary.", "",
        f"**Result SHA-256:** `{payload['result_sha256']}`", "",
        "Nothing here authorizes selection, allocation, deployment, orders or trades.",
    ]
    MEMO.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(payload["result_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
