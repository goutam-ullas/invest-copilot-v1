#!/usr/bin/env python3
"""Assemble the F8.7 pre-decision frontier package with D3 kept fail-closed."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "api"
sys.path.insert(0, str(API))

from app.fund_policy.forward_decision_kit_v1 import assemble_point_row, validate_kit
from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES, FRONTIER_POINTS
from app.fund_policy.regime_probability_v1 import (
    dirichlet_marginal_intervals,
    jeffreys_climatology,
    persistence_forecast,
    transition_matrix,
)


FILES = {
    "frontier_v9": ROOT / "docs" / "fund" / "v9-frontier-convergence-kit-v1-2026-08-15.json",
    "simulation": ROOT / "docs" / "fund" / "f8-unconditional-forward-simulation-v1-2026-08-20.json",
    "scenarios_d6": ROOT / "docs" / "fund" / "d6-base-scenario-robustness-result-v1-2026-08-15.json",
    "d7_preview": ROOT / "docs" / "fund" / "strategic-d7-directional-preview-v1-2026-08-20.json",
    "d3_status": API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "execution-evidence" / "d3-provisional-status-latest.json",
    "tax_status": ROOT / "docs" / "fund" / "stage2-dutch-tax-measurement-status-2026-08-06.json",
    "regime_labels": API / ".fund-account-truth" / "pilot_project_owner_personal_fund" / "f8-regime-v1" / "core-feature-label-panel-v1.json",
}
PUBLIC_JSON = ROOT / "docs" / "fund" / "f8-forward-frontier-decision-preview-v1-2026-08-20.json"
PUBLIC_MD = ROOT / "docs" / "fund" / "f8-forward-frontier-decision-preview-v1-2026-08-20.md"


def main() -> None:
    raw = {name: path.read_bytes() for name, path in FILES.items()}
    data = {name: json.loads(value) for name, value in raw.items()}
    frontier_points = {item["point_id"]: item for item in data["frontier_v9"]["points"]}
    scenario_points = {item["point_id"]: item for item in data["scenarios_d6"]["points"]}
    cost_points = {
        item["point_id"]: item
        for item in data["d7_preview"]["current_entry_cost_preview"]["frontier_known_sleeve_contributions"]
    }
    rows = [
        assemble_point_row(
            frontier_points[point],
            {case: data["simulation"]["results"][case][point] for case in ("pessimistic", "central", "optimistic")},
            scenario_points[point]["scenario_results"],
            cost_points[point],
        )
        for point in FRONTIER_POINTS
    ]
    validate_kit(rows, decision_armed=False)

    labels = [item["state"] for item in data["regime_labels"]["quarterly_labels"]]
    current_state = labels[-1]
    state_baselines = {
        "climatology": jeffreys_climatology(labels, CORE_STATES),
        "persistence": persistence_forecast(current_state, transition_matrix(labels, CORE_STATES)),
    }
    climatology_counts_raw = Counter(labels)
    transition_counts_raw = Counter(
        target for source, target in zip(labels[:-1], labels[1:], strict=True)
        if source == current_state
    )
    state_uncertainty = {
        "method": "Jeffreys_Dirichlet_marginal_90pct_credible_intervals",
        "draws": 20_000,
        "climatology": dirichlet_marginal_intervals(
            {state: climatology_counts_raw[state] for state in CORE_STATES},
            CORE_STATES,
            seed=8_202_026,
        ),
        "persistence": dirichlet_marginal_intervals(
            {state: transition_counts_raw[state] for state in CORE_STATES},
            CORE_STATES,
            seed=8_202_027,
        ),
    }
    d3_slots = data["d3_status"]["slots"]
    d3_summary = {
        "all_enabled_slots_satisfied": data["d3_status"]["all_enabled_slots_satisfied"],
        "slots": [
            {
                "slot_id": slot["slot_id"],
                "complete_sessions": slot["complete_sessions"],
                "eligible_observations": slot["eligible_observations"],
                "minimum_sessions": slot["minimum_sessions"],
                "sufficiency_satisfied": slot["sufficiency_satisfied"],
            }
            for slot in d3_slots
        ],
    }
    blockers = [
        "D3 provisional five-session gate is incomplete for every enabled listing.",
        "EXXY broad commodities has zero eligible observations, so R04-R14 entry-cost previews are incomplete.",
        "D7 formal after-cost metric admission and decision-date regret remain unavailable.",
        "The owner risk-point procedure remains disarmed until full D3 evidence and material adjacent comparisons are complete.",
    ]
    result = {
        "artifact": "f8-forward-frontier-decision-preview-v1",
        "as_of": date.today().isoformat(),
        "status": "PRE_DECISION_PREVIEW_D3_BLOCKED",
        "authority": {
            "allocation": False,
            "deployment": False,
            "orders_or_trades": False,
            "risk_point_selection": False,
            "owner_decision_armed": False,
        },
        "source_bindings": {name: hashlib.sha256(value).hexdigest() for name, value in raw.items()},
        "current_core_state": {
            "state": current_state,
            "latest_label_month": data["regime_labels"]["quarterly_labels"][-1]["month"],
            "next_quarter_baselines": state_baselines,
            "uncertainty": state_uncertainty,
            "portfolio_return_weight": "NONE_CONDITIONAL_RETURN_MODELS_REJECTED",
        },
        "points": rows,
        "d3_status": d3_summary,
        "tax": {
            "status": data["tax_status"]["status"],
            "provisional_tax_reserve_eur": data["tax_status"]["accepted_measurement"]["tax_reserve_retained_within_mandate_eur"],
            "deducted_from_forward_returns": False,
            "ranking_permitted": False,
        },
        "decision_blockers": blockers,
        "evidence_boundaries": [
            "Forward simulation ranges use current structural anchors and modern residual risk; they are not century worst cases.",
            "D6 scenario returns are 12-month assumption sensitivities with no probabilities.",
            "Clean-lagged global century evidence is non-PIT discovery/stress evidence and omits gold, commodities, and inflation-linked bonds.",
            "D3 entry costs are directional previews, not admitted implementation costs.",
            "Tax is provisional and reported separately; it cannot rank points.",
        ],
    }
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    result["result_sha256"] = hashlib.sha256(canonical).hexdigest()
    PUBLIC_JSON.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# F8 Forward Frontier Decision Preview V1",
        "",
        f"**Status:** `{result['status']}`  ",
        f"**Result SHA-256:** `{result['result_sha256']}`  ",
        "**Authority:** research preview only; no risk point selected and no allocation, deployment, orders, or trades",
        "",
        "## What The New Research Resolved",
        "",
        "The return level now comes from current yields, valuation and explicit structural assumptions rather than extrapolating the 2012-2026 bull market. The longer ALFRED record made six core regimes scoreable, but the forecast candidate lost to persistence and state-conditioned portfolio returns failed at every frontier point. Regime probabilities therefore carry no portfolio-return weight. D6 regimes remain transparent stress cases without probabilities.",
        "",
        "## Current State Baselines",
        "",
        f"The latest core label is `{current_state}` at {result['current_core_state']['latest_label_month']}. These probabilities describe the next state only; they do not change expected portfolio performance.",
        "",
        "| State | Climatology (90% interval) | Persistence from current state (90% interval) |",
        "|---|---:|---:|",
    ]
    for state in CORE_STATES:
        ci = state_uncertainty["climatology"][state]
        pi = state_uncertainty["persistence"][state]
        lines.append(
            f"| {state} | {state_baselines['climatology'][state]:.1%} ({ci['lower_90']:.1%}-{ci['upper_90']:.1%}) | {state_baselines['persistence'][state]:.1%} ({pi['lower_90']:.1%}-{pi['upper_90']:.1%}) |"
        )
    lines.extend([
        "",
        "## Composition And Forward Range",
        "",
        "All returns are nominal annualized ten-year model outcomes before transition cost and provisional tax.",
        "",
        "| Point | Equity / nominal / linkers / gold / commodities / cash | Pessimistic median | Central p05 / median / p95 | Optimistic median | Central real median |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for row in rows:
        w = row["weights"]
        f = row["forward_structural_simulation"]
        lines.append(
            f"| {row['point_id']} | {w['global_equity']:.0%} / {w['nominal_bonds']:.0%} / {w['inflation_linked_bonds']:.0%} / {w['gold']:.0%} / {w['broad_commodities']:.0%} / {w['cash']:.0%} | {f['pessimistic_nominal_median']:.1%} | {f['central_nominal']['p05']:.1%} / {f['central_nominal']['p50']:.1%} / {f['central_nominal']['p95']:.1%} | {f['optimistic_nominal_median']:.1%} | {f['central_real']['p50']:.1%} |"
        )
    lines.extend([
        "",
        "## Loss And Endurance Evidence",
        "",
        "The simulated drawdown and named scenarios are different objects. The century column is a generic three-asset global stress proxy and can be much worse.",
        "",
        "| Point | Simulated central median / adverse max drawdown | D6 stagflation point | D6 liquidity point | Century max real drawdown | Longest real underwater |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for row in rows:
        f = row["forward_structural_simulation"]
        s = row["named_12m_scenarios_no_probabilities"]
        c = row["global_century_clean_lagged"]
        lines.append(
            f"| {row['point_id']} | {f['central_maximum_drawdown']['p50']:.1%} / {f['central_maximum_drawdown']['p05']:.1%} | {s['stagflation_positive_stock_bond_correlation']['point']:.1%} | {s['liquidity_crisis']['point']:.1%} | {c['maximum_real_drawdown']:.1%} | {c['longest_real_underwater_years']}y |"
        )
    lines.extend([
        "",
        "## D3 And Decision Status",
        "",
        "| Point | Provisional median entry cost | Measured weight | Missing sleeve |",
        "|---|---:|---:|---|",
    ])
    for row in rows:
        cost = row["provisional_entry_cost"]
        lines.append(f"| {row['point_id']} | {cost['basis_points']['median']:.2f} bp | {cost['measured_weight']:.1%} | {', '.join(cost['missing_sleeves']) or 'none'} |")
    lines.extend([
        "",
        "The provisional Dutch tax reserve is EUR 3,036.01 and is not deducted from the returns above. It cannot rank points.",
        "",
        "The owner decision remains blocked: D3 has not reached five complete sessions on any listing, EXXY has zero eligible observations, and formal D7 after-cost admission is incomplete. This preview prepares the decision; it does not fire it.",
    ])
    PUBLIC_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"path": str(PUBLIC_JSON.relative_to(ROOT)), "sha256": result["result_sha256"], "status": result["status"]}, sort_keys=True))


if __name__ == "__main__":
    main()
