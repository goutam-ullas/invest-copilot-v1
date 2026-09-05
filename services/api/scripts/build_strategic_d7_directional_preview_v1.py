#!/usr/bin/env python3
"""Build the bounded D7 directional preview from current D3 evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.execution_evidence_schedule import (  # noqa: E402
    load_execution_evidence_schedule,
    retained_observations,
)
from app.fund_policy.strategic_d7_directional_preview import (  # noqa: E402
    buy_cost_samples,
    combine_sleeve_costs,
    return_summary,
)
from app.fund_policy.strategic_d3_staged_evidence import staged_status  # noqa: E402


OWNER = "pilot_project_owner_personal_fund"
SCHEDULE = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_d3.json"
TRANSITION = ROOT / "services/api/config/fund_transition/pilot_project_owner_personal_fund_d3.json"
GROSS_PANEL = ROOT / f"services/api/.fund-account-truth/{OWNER}/d7-measurement/gross-benchmark-panel-v3.json"
FRONTIER = ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", default="2026-08-20")
    parser.add_argument("--version", default="v1", choices=("v1", "v2"))
    args = parser.parse_args(argv)
    as_of = args.as_of
    private_output = ROOT / (
        f"services/api/.fund-account-truth/{OWNER}/d7-measurement/"
        f"directional-preview-{args.version}.json"
    )
    public_output = ROOT / f"docs/fund/strategic-d7-directional-preview-{args.version}-{as_of}.json"
    memo_output = ROOT / f"docs/fund/strategic-d7-directional-preview-{args.version}-{as_of}.md"
    config = load_execution_evidence_schedule(SCHEDULE, owner_profile_id=OWNER, repo_root=ROOT)
    transition = json.loads(TRANSITION.read_text(encoding="utf-8"))
    gross = json.loads(GROSS_PANEL.read_text(encoding="utf-8"))
    frontier = json.loads(FRONTIER.read_text(encoding="utf-8"))
    nav = float(transition["signed_deployable_capital_eur"])
    commission = transition["execution_scenarios"]["primary_book_direct_fixed"]
    instruments = {item["instrument_id"]: item for item in config.registry["instruments"]}
    records = retained_observations(config)
    records_by_sleeve = {}
    symbols = {}
    for entry in config.roster:
        sleeve = instruments[entry.instrument_id]["sleeve"]
        symbols[sleeve] = entry.symbol
        records_by_sleeve[sleeve] = [
            row for row in records if row.slot_id == entry.slot_id and row.status == "eligible"
        ]

    def cost(sleeve: str, weight: float):
        rows = records_by_sleeve.get(sleeve, [])
        if not rows or weight <= 0:
            return None
        return buy_cost_samples(
            rows,
            target_notional_eur=nav * weight,
            commission_rate_bps=float(commission["rate_bps"]),
            commission_minimum_eur=float(commission["minimum_eur"]),
        )

    l1_cost = cost("global_equity", 1.0)
    l2_sleeves = {
        "global_equity": cost("global_equity", 0.6),
        "nominal_bonds": cost("nominal_government_bonds", 0.4),
    }
    l2_cost = combine_sleeve_costs(l2_sleeves, {"global_equity": 0.6, "nominal_bonds": 0.4})

    frontier_costs = []
    sleeve_alias = {"nominal_bonds": "nominal_government_bonds"}
    for point in frontier["points"]:
        weights = dict(zip(point["composition"]["sleeve_order"], point["composition"]["binary64_weights"]))
        costs = {
            sleeve: cost(sleeve_alias.get(sleeve, sleeve), weight)
            for sleeve, weight in weights.items()
        }
        frontier_costs.append({
            "point_id": point["point_id"],
            "weights": weights,
            **combine_sleeve_costs(costs, weights),
        })

    payload = {
        "schema_version": "1.0",
        "artifact": "strategic_d7_directional_preview",
        "owner_profile_id": OWNER,
        "as_of_date": as_of,
        "status": "DIRECTIONAL_RESEARCH_PREVIEW_NOT_METRIC_ADMISSION",
        "d3_provisional_gate_snapshot": staged_status(config, stage="provisional"),
        "gross_benchmark_history": {
            name: return_summary(values) for name, values in gross["series"].items()
        },
        "current_entry_cost_preview": {
            "basis": "one_time_buy_cost_direct_primary_fixed_visible_book_plus_commission",
            "L1_world_equity": {"symbol": symbols["global_equity"], **l1_cost},
            "L2_balanced_60_40": {
                "symbols": {"global_equity": symbols["global_equity"], "nominal_bonds": symbols["nominal_government_bonds"]},
                "sleeves": l2_sleeves,
                **l2_cost,
            },
            "frontier_known_sleeve_contributions": frontier_costs,
        },
        "tax_context": {
            "provisional_tax_eur": frontier["tax_context"]["provisional_tax_eur"],
            "deducted_from_returns": False,
            "treatment": "reported_separately",
        },
        "unavailable": {
            "L0_starting_account": "no admitted monthly starting-account series in this preview",
            "L2_recurring_rebalance_cost": "current observations support an initial entry estimate only",
            "L3_formal_implementation_cost": "D3 five-session gate is incomplete",
            "L4_behavior_gap": "no selected policy or implementation history",
            "decision_date_regret": "no risk-point decision has been taken",
            "volatility_matched_sp500_context": "policy return series is not selected",
            "broad_commodities": "EXXY has zero eligible D3 observations",
        },
        "interpretation_limits": [
            "Gross history is not an admitted after-cost scoreboard.",
            "Entry costs are directional ranges from fewer than five complete sessions.",
            "Timing substitutions are included only where owner-authorized and timing-only.",
            "Known-sleeve frontier costs are lower bounds whenever broad commodities are missing.",
            "No ranking, selection, allocation, or performance inference is authorized.",
        ],
        "source_bindings": {
            "gross_panel_sha256": digest(GROSS_PANEL),
            "schedule_sha256": digest(SCHEDULE),
            "transition_contract_sha256": digest(TRANSITION),
            "frontier_kit_sha256": digest(FRONTIER),
        },
        "authority": {
            "metric_admission": False,
            "ranking": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    private_output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    private_output.write_bytes(canonical(payload))
    public = dict(payload)
    public["private_result_sha256"] = digest(private_output)
    public_output.write_bytes(canonical(public))

    l1 = payload["current_entry_cost_preview"]["L1_world_equity"]["estimated_one_time_entry_cost_bps"]
    l2 = payload["current_entry_cost_preview"]["L2_balanced_60_40"]["known_sleeve_cost_contribution_bps"]
    memo = f"""# D7 directional preview {args.version}

**As of:** {as_of}
**Status:** directional research preview; not metric admission

## What the early evidence says

The current D3 sample supports a provisional **one-time entry-cost range**, not an admitted after-cost performance record. A full-capital SPYI entry measures **{l1['minimum']:.2f}-{l1['maximum']:.2f} bp** (median {l1['median']:.2f} bp). The initial 60/40 SPYI/EUNH benchmark measures **{l2['minimum']:.2f}-{l2['maximum']:.2f} bp** (median {l2['median']:.2f} bp). Every eligible observation filled the tested visible notional.

These estimates include the configured direct-primary fixed commission and observed buy-side spread/book cost. They do not estimate recurring rebalancing costs.

SPYI, XEON, IBCI and EUNH have passed the five-session provisional gate. EGLN has twenty eligible observations but only four complete sessions. EXXY has no eligible observation. D3 as a six-instrument package is therefore incomplete.

## Benchmark context

| Gross series | Period | Months | Annualized return | Volatility | Max drawdown |
|---|---:|---:|---:|---:|---:|
"""
    for name in ("L1_world_equity_gross_eur", "L2_balanced_60_40_gross_eur_monthly_rebalanced", "SPY_investable_sp500_proxy_gross_eur", "EUR_synthetic_cash_gross"):
        row = payload["gross_benchmark_history"][name]
        memo += f"| {name} | {row['start_month']} to {row['end_month']} | {row['monthly_observations']} | {row['gross_annualized_return']:.1%} | {row['gross_annualized_volatility']:.1%} | {row['gross_maximum_drawdown']:.1%} |\n"
    memo += """

The historical figures are gross research context only. They are not mutually comparable over identical periods, and the modern window has limited independent long-horizon evidence.

## What remains unavailable

- Formal L1/L2 after-cost admission and L3 implementation cost until the complete D3 instrument package is resolved.
- Recurring 60/40 rebalance costs, the starting-account comparison, behavior gap, decision regret, and the volatility-matched S&P context line.
- Complete cost estimates for frontier points containing broad commodities because EXXY has no eligible observations. R16 has zero commodity weight; its known-sleeve estimate is complete on that narrow dimension, but still provisional.

## Decision boundary

This preview does not rank candidates, select a risk point, amend the mandate, allocate capital, place orders, or authorize trades. Provisional tax remains separate from fund returns.
"""
    memo_output.write_text(memo, encoding="ascii")
    print(json.dumps({
        "public_output": str(public_output.relative_to(ROOT)),
        "public_sha256": digest(public_output),
        "private_sha256": digest(private_output),
        "memo": str(memo_output.relative_to(ROOT)),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
