#!/usr/bin/env python3
"""Build the bounded CNE1 conditional forward-range artifact."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.china_equity_forward_scenarios_v1 import scenario_range


CONFIG = ROOT / "services/api/config/fund_research/china_equity_forward_scenarios_v1.json"
OUT = ROOT / "docs/fund/china-equity-cne1-forward-scenarios-v1-2026-08-30.json"
MEMO = ROOT / "docs/fund/china-equity-cne1-forward-scenarios-v1-2026-08-30.md"


def main() -> int:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    inputs = config["current_inputs"]
    results = {}
    for name, scenario in config["scenarios"].items():
        results[name] = {
            f"annualized_nominal_eur_return_{horizon}y": scenario_range(
                scenario,
                dividend_yield=inputs["dividend_yield"],
                current_forward_pe=inputs["current_forward_pe"],
                annual_fee=inputs["annual_fee"],
                horizon_years=horizon,
            )
            for horizon in config["horizons_years"]
        }
        results[name]["assumptions"] = scenario
    result = {
        "artifact": "china_equity_cne1_forward_scenarios_v1",
        "status": config["status"],
        "current_inputs": inputs,
        "scenario_results": results,
        "severe_access_impairment": config["severe_access_impairment"],
        "method": "multiplicative dividend_x_EPS_growth_x_valuation_normalization_x_EUR_currency_x_fee decomposition",
        "boundaries": [
            "conditional arithmetic, not a forecast or probability model",
            "EPS, terminal valuation and currency bands are explicit research assumptions, not estimated parameters",
            "does not model path-dependent drawdown, correlation, tax, transition cost or geopolitical probability",
            "must be combined with frontier risk and stress evidence before any owner decision",
        ],
        "config_sha256": hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
        "authority": config["authority"],
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")
    lines = [
        "# China Equity CNE1 Forward Scenarios V1", "",
        "**Status:** conditional research ranges; no probabilities or selection  ",
        "**Authority:** no allocation, deployment, orders or trades", "",
        "## Starting Conditions", "",
        f"MSCI China forward P/E {inputs['current_forward_pe']:.2f}, trailing P/E {inputs['trailing_pe']:.2f}, dividend yield {inputs['dividend_yield']:.2%}, and ICHN fee {inputs['annual_fee']:.2%}.", "",
        "## Conditional Annualized Nominal EUR Returns", "",
        "| Scenario | 3-year range | 10-year range |", "|---|---:|---:|",
    ]
    for name, rows in results.items():
        r3 = rows["annualized_nominal_eur_return_3y"]
        r10 = rows["annualized_nominal_eur_return_10y"]
        lines.append(f"| {name.replace('_', ' ')} | {r3['low']:.1%} to {r3['high']:.1%} | {r10['low']:.1%} to {r10['high']:.1%} |")
    lines += ["", "The wide ranges are the result, not a defect to hide. They show how strongly a low starting multiple can be outweighed by earnings, currency and terminal-valuation paths. No probability is assigned. Severe access impairment is retained separately as a conditional 50%-100% terminal-loss event.", "", "These ranges cannot rescue the unconditional historical overweight or authorize a China weight."]
    MEMO.write_text("\n".join(lines) + "\n", encoding="ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
