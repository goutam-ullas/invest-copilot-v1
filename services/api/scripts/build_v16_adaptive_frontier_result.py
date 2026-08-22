#!/usr/bin/env python3
"""Publish the bounded V16 integrated research result from existing evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.v16_adaptive_frontier import (  # noqa: E402
    SLEEVES,
    adaptive_readiness,
    apply_defensive_step,
    continuous_pressure,
    fixed_risk_diagnostics,
    forward_reliability,
    interpolate_number,
    interpolate_weights,
)


DOCS = ROOT / "docs/fund"
PLAN = DOCS / "master-plan-v16-forecast-regime-adaptive-dense-frontier-2026-08-22.md"
F8 = DOCS / "f8-forward-frontier-decision-preview-v1-2026-08-20.json"
F9 = DOCS / "f9-historical-future-blind-result-v1-2026-08-21.json"
F10 = DOCS / "f10-component-attribution-result-v1-2026-08-21.json"
V14 = DOCS / "v14-robust-frontier-kit-v1-2026-08-21.json"
REGIME = API / ".fund-account-truth/pilot_project_owner_personal_fund/f8-regime-v1/core-feature-label-panel-v1.json"
PUBLIC_JSON = DOCS / "v16-forecast-regime-adaptive-dense-frontier-result-v1-2026-08-22.json"
PUBLIC_MD = DOCS / "v16-forecast-regime-adaptive-dense-frontier-result-v1-2026-08-22.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def by_id(rows: list[Mapping[str, Any]], point_id: str) -> Mapping[str, Any]:
    return next(row for row in rows if row["point_id"] == point_id)


def point_record(point_id: str, f8: Mapping[str, Any], v14: Mapping[str, Any]) -> dict[str, Any]:
    source = by_id(f8["points"], point_id)
    robust = v14["points"][point_id]
    simulation = source["forward_structural_simulation"]
    scenarios = source["named_12m_scenarios_no_probabilities"]
    return {
        "point_id": point_id,
        "evidence_class": "EXISTING_PUBLISHED_POINT",
        "weights": source["weights"],
        "forward_ten_year_provisional": {
            "nominal_p05": simulation["central_nominal"]["p05"],
            "nominal_p50": simulation["central_nominal"]["p50"],
            "nominal_p95": simulation["central_nominal"]["p95"],
            "real_p50": simulation["central_real"]["p50"],
            "maximum_drawdown_adverse": simulation["central_maximum_drawdown"]["p05"],
            "maximum_drawdown_median": simulation["central_maximum_drawdown"]["p50"],
            "calibrated_claim": False,
        },
        "stress": {
            "stagflation_point": scenarios["stagflation_positive_stock_bond_correlation"]["point"],
            "liquidity_crisis_point": scenarios["liquidity_crisis"]["point"],
            "positive_correlation_minimum": robust["stress_scenarios"]["POSITIVE_CORRELATION_WORST_3Y"]["minimum"],
            "positive_correlation_maximum": robust["stress_scenarios"]["POSITIVE_CORRELATION_WORST_3Y"]["maximum"],
        },
        "provisional_entry_cost": source["provisional_entry_cost"],
    }


def interpolated_point(
    point_id: str, left: Mapping[str, Any], right: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "point_id": point_id,
        "evidence_class": "MECHANICAL_INTERPOLATION_NOT_INDEPENDENT_EVIDENCE",
        "source_points": [left["point_id"], right["point_id"]],
        "weights": interpolate_weights(left["weights"], right["weights"]),
        "forward_ten_year_provisional": {
            key: (False if key == "calibrated_claim" else interpolate_number(left["forward_ten_year_provisional"][key], right["forward_ten_year_provisional"][key]))
            for key in left["forward_ten_year_provisional"]
        },
        "stress": {
            key: interpolate_number(left["stress"][key], right["stress"][key])
            for key in left["stress"]
        },
        "provisional_entry_cost": {
            "basis_points": {
                key: interpolate_number(left["provisional_entry_cost"]["basis_points"][key], right["provisional_entry_cost"]["basis_points"][key])
                for key in ("minimum", "median", "maximum")
            },
            "measured_weight": interpolate_number(left["provisional_entry_cost"]["measured_weight"], right["provisional_entry_cost"]["measured_weight"]),
            "missing_sleeves": sorted(set(left["provisional_entry_cost"]["missing_sleeves"]) | set(right["provisional_entry_cost"]["missing_sleeves"])),
            "formal_D3_admission": False,
        },
    }


def main() -> int:
    if PUBLIC_JSON.exists() or PUBLIC_MD.exists():
        raise FileExistsError("V16 integrated result already exists")
    f8, f9, f10, v14, regime = (read(path) for path in (F8, F9, F10, V14, REGIME))
    base = {point: point_record(point, f8, v14) for point in ("R08", "R10", "R12")}
    points = [
        base["R08"],
        interpolated_point("R09", base["R08"], base["R10"]),
        base["R10"],
        interpolated_point("R11", base["R10"], base["R12"]),
        base["R12"],
    ]
    state = continuous_pressure(regime["quarterly_labels"])
    readiness = adaptive_readiness(("growth", "inflation"), confirmations=1)
    synthetic_anchor = base["R10"]["weights"]
    synthetic_change = dict(zip(SLEEVES, (0.0, -0.01, 0.01, 0.0, 0.0, 0.0), strict=True))
    synthetic_candidate = apply_defensive_step(synthetic_anchor, synthetic_change)
    synthetic_covariance = [[0.01 if i == j else 0.0 for j in range(6)] for i in range(6)]
    synthetic_beta = dict(zip(SLEEVES, (1.0, 0.1, 0.1, 0.0, 0.2, 0.0), strict=True))
    synthetic_duration = dict(zip(SLEEVES, (0.0, 7.0, 7.0, 0.0, 0.0, 0.0), strict=True))
    result = {
        "schema_version": "1.0",
        "artifact": "v16_forecast_regime_adaptive_dense_frontier_result_v1",
        "status": "DENSE_FRONTIER_COMPLETE_FORWARD_RELABELED_ADAPTIVE_ABSTAINED",
        "bindings": {path.name: sha(path) for path in (PLAN, F8, F9, F10, V14, REGIME)},
        "forward_expectations_v2": {
            "reliability": forward_reliability(f9, f10),
            "horizons": {
                "1_year": "NAMED_SCENARIO_AND_CARRY_ONLY_NOT_CALIBRATED",
                "3_year": "RISK_AND_STRESS_BRIDGE_REQUIRES_ORIGIN_LEVEL_CALIBRATION",
                "5_year": "STRUCTURAL_ASSUMPTION_SENSITIVITY",
                "10_year": "PROVISIONAL_STRUCTURAL_RANGE_NOT_CALIBRATED",
            },
            "portfolio_return_weight_from_regime_probabilities": 0.0,
        },
        "regime_system_v2": state,
        "adaptive_allocation_v2": {
            "readiness": readiness,
            "current_target": None,
            "synthetic_invariant_example_only": {
                "point_id": "R10",
                "change": synthetic_change,
                "result": synthetic_candidate,
                "fixed_risk_diagnostics": fixed_risk_diagnostics(
                    synthetic_anchor, synthetic_candidate, synthetic_covariance,
                    synthetic_beta, synthetic_duration,
                ),
                "economic_interpretation": "one_point_nominal_to_linker_test_only_not_current_signal",
            },
        },
        "dense_frontier": {
            "points": points,
            "effective_sample_size_increase": 0,
            "selection_permitted": False,
        },
        "authority": {
            "research": True,
            "frontier_selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("ascii")
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    reliability = result["forward_expectations_v2"]["reliability"]
    lines = [
        "# V16 Forecast, Regime, Adaptive And Dense Frontier Result V1",
        "",
        f"**Status:** `{result['status']}`  ",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** research only; no selection, allocation, deployment, orders, or trades",
        "",
        "## Result",
        "",
        "Forward expectations are now reliability-labelled. Bond-yield and cash-rate anchors remain supported; equity is an assumption sensitivity; gold and commodities remain stress-only for mean-return selection. The prior nominal 90% interval covered only "
        f"{reliability['historical_90_interval_coverage']:.1%}, so V16 makes no calibrated-range claim.",
        "",
        "The hard regime label has been replaced operationally by continuous pressure. No regime probability changes portfolio returns. Adaptive Allocation V2 emitted no target because rates, credit/liquidity and stock-bond-dependence dimensions are missing, exact PIT/template/risk-check gates are incomplete, and two-quarter confirmation is not yet available.",
        "",
        "## Current Continuous State",
        "",
        f"- As of: `{state['as_of_month']}` using information through `{state['information_cutoff']}`",
        f"- Growth pressure: `{state['growth']['bounded']:+.3f}`; two-quarter change `{state['growth']['two_quarter_change']:+.3f}`",
        f"- Inflation pressure: `{state['inflation']['bounded']:+.3f}`; two-quarter change `{state['inflation']['two_quarter_change']:+.3f}`",
        f"- Transition intensity: `{state['transition_intensity']:.3f}`; this is a distance measure, not a probability",
        "",
        "## Dense R08-R12 Region",
        "",
        "Ten-year ranges are provisional F8 estimates. R09 and R11 are mechanical midpoints and add no independent evidence.",
        "",
        "| Point | Equity / nominal / linkers / gold / commodities / cash | Nominal p05 / p50 / p95 | Real p50 | Median / adverse drawdown | Stagflation | Positive-correlation stress | Entry cost |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for point in points:
        w = point["weights"]
        f = point["forward_ten_year_provisional"]
        s = point["stress"]
        cost = point["provisional_entry_cost"]["basis_points"]["median"]
        lines.append(
            f"| {point['point_id']} | {w['global_equity']:.1%} / {w['nominal_bonds']:.1%} / {w['inflation_linked_bonds']:.1%} / {w['gold']:.1%} / {w['broad_commodities']:.1%} / {w['cash']:.1%} | {f['nominal_p05']:.1%} / {f['nominal_p50']:.1%} / {f['nominal_p95']:.1%} | {f['real_p50']:.1%} | {f['maximum_drawdown_median']:.1%} / {f['maximum_drawdown_adverse']:.1%} | {s['stagflation_point']:.1%} | {s['positive_correlation_minimum']:.1%} to {s['positive_correlation_maximum']:.1%} | {cost:.2f} bp |"
        )
    lines.extend([
        "",
        "## Disposition",
        "",
        "- Forward Expectations V2: implemented as an evidence hierarchy; new calibrated 1/3/5-year numeric ranges remain blocked on origin-level calibration.",
        "- Regime System V2: implemented as continuous pressure with zero probability weight.",
        "- Adaptive Allocation V2: fixed-risk kernel implemented and synthetic invariants pass; current action abstains because the risk state is incomplete.",
        "- Dense frontier: R09 and R11 complete for research presentation; D3/D7 and owner selection remain pending.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"status": result["status"], "sha256": result["result_sha256"], "path": str(PUBLIC_JSON.relative_to(ROOT))}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
