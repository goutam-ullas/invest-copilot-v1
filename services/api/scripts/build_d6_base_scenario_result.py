#!/usr/bin/env python3
"""Publish the bound base-D6 seven-point robustness result."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d6_base_scenario_robustness as d6  # noqa: E402


V7 = ROOT / "docs/fund/v7-frontier-convergence-kit-v1-2026-08-15.json"
CONTRACT = ROOT / "docs/fund/d6-base-scenario-assumption-contract-v1-2026-08-15.json"
CONTRACT_SHA256 = "1e4c3b1ceafbd45c0fe5e68b154a1aee02d1b7bc0f658761391b82096c251f6b"
OUTPUT = ROOT / "docs/fund/d6-base-scenario-robustness-result-v1-2026-08-15.json"
MEMO = ROOT / "docs/fund/d6-base-scenario-robustness-result-v1-2026-08-15.md"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _points(v7: dict) -> list[dict]:
    return [
        {
            "point_id": point["point_id"],
            "weights": dict(zip(
                point["composition"]["sleeve_order"],
                point["composition"]["binary64_weights"],
                strict=True,
            )),
        }
        for point in v7["points"]
    ]


def _publish_pair(result_raw: bytes, memo_raw: bytes) -> str:
    if OUTPUT.exists() or MEMO.exists():
        if OUTPUT.exists() and MEMO.exists() and OUTPUT.read_bytes() == result_raw and MEMO.read_bytes() == memo_raw:
            return "ALREADY_IDENTICAL"
        raise FileExistsError("D6 result publication path already exists or is partial")
    with OUTPUT.open("xb") as handle:
        handle.write(result_raw)
    with MEMO.open("xb") as handle:
        handle.write(memo_raw)
    return "PUBLISHED_NEW"


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def main() -> None:
    v7_raw = V7.read_bytes()
    contract_raw = CONTRACT.read_bytes()
    if _sha(v7_raw) != d6.V7_SOURCE_SHA256 or _sha(contract_raw) != CONTRACT_SHA256:
        raise ValueError("D6 result input binding differs")
    v7 = json.loads(v7_raw)
    contract = json.loads(contract_raw)
    points = _points(v7)
    result = d6.evaluate(contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)
    result_raw = d6.canonical_bytes(result)
    result_cases = [
        case
        for point in result["points"]
        for scenario in point["scenario_results"]
        for case in scenario["cases"]
    ]
    portfolio_values = [case["portfolio_return"] for case in result_cases]
    contribution_values = [
        value for case in result_cases for value in case["sleeve_contributions"].values()
    ]

    by_scenario = {
        scenario_id: {
            point["point_id"]: next(
                scenario for scenario in point["scenario_results"]
                if scenario["scenario_id"] == scenario_id
            )
            for point in result["points"]
        }
        for scenario_id in d6.SCENARIO_IDS
    }
    lines = [
        "# D6 Base Scenario Robustness Result V1",
        "",
        "**Status:** assumption-conditioned research result; no forecast, ranking, selection, or investment authority.",
        "",
        "Every cell is the exact V7 strategic weight vector applied to one complete declared 12-month scenario case. The ranges are sensitivity bounds, not probabilities or confidence intervals. Narratives overlap, so no cross-scenario average, score, or expected return is calculated.",
        "",
        "| Scenario | R04 L/P/U | R06 L/P/U | R08 L/P/U | R10 L/P/U | R12 L/P/U | R14 L/P/U | R16 L/P/U |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scenario_id in d6.SCENARIO_IDS:
        row = by_scenario[scenario_id]
        values = []
        for point_id in d6.POINT_IDS:
            cases = {case["case_id"]: case for case in row[point_id]["cases"]}
            values.append(" / ".join(_pct(cases[case]["portfolio_return"]) for case in d6.CASE_IDS))
        lines.append(f"| {row['R04']['label']} | " + " | ".join(values) + " |")
    lines += [
        "",
        "## Interpretation",
        "",
        "- Disinflationary and productivity-upside assumptions reward greater equity exposure; this is arithmetic conditional on the declared vectors, not a return forecast.",
        "- Stagflation, deflationary contraction, and liquidity assumptions produce progressively larger losses as equity weight rises. Nominal bonds diversify deflation and liquidity in this new policy board but co-lose with equities under the explicit stagflation and fiscal cases.",
        "- Inflation-linked bonds, gold, commodities, and cash contribute differently by narrative; the JSON preserves every one of the 1,008 sleeve contributions rather than hiding them in a score.",
        "- Prolonged real stagnation is only the declared first-year nominal market effect. Multi-year real-wealth endurance remains in D4/D4G and is not inferred from this table.",
        "",
        "## Content Sanity",
        "",
        f"- Portfolio rows: `{result['portfolio_row_count']}` (required: `168`).",
        f"- Portfolio-return minimum / maximum: `{_pct(min(portfolio_values))}` / `{_pct(max(portfolio_values))}`.",
        f"- Portfolio-return signs: negative `{sum(value < 0 for value in portfolio_values)}`, zero `{sum(value == 0 for value in portfolio_values)}`, positive `{sum(value > 0 for value in portfolio_values)}`.",
        f"- Sleeve-contribution cells: `{result['contribution_cell_count']}` (required: `1008`).",
        f"- Sleeve-contribution minimum / maximum: `{_pct(min(contribution_values))}` / `{_pct(max(contribution_values))}`.",
        f"- Sleeve-contribution signs: negative `{sum(value < 0 for value in contribution_values)}`, zero `{sum(value == 0 for value in contribution_values)}`, positive `{sum(value > 0 for value in contribution_values)}`.",
        f"- Reconciled rows: `{sum(case['contributions_reconcile'] is True for case in result_cases)}` / `168`.",
        f"- First result cell: `{result['points'][0]['scenario_results'][0]['cases'][0]}`.",
        f"- Last result cell: `{result['points'][-1]['scenario_results'][-1]['cases'][-1]}`.",
        "- All rows use the same 12-month EUR-equivalent nominal total-return, pre-tax, pre-implementation-cost convention.",
        "",
        f"- Result SHA-256: `{_sha(result_raw)}`",
        f"- Contract SHA-256: `{CONTRACT_SHA256}`",
        f"- Assumption-pack SHA-256: `{d6.ASSUMPTION_PACK_SHA256}`",
        f"- V7 source SHA-256: `{d6.V7_SOURCE_SHA256}`",
        f"- Frontier-composition SHA-256: `{d6.FRONTIER_COMPOSITION_SHA256}`",
        "",
        "No scenario probability, cross-scenario aggregation, winner, tactical response, allocation, deployment, order, or trade is created.",
        "",
    ]
    memo_raw = "\n".join(lines).encode("ascii")
    publication_status = _publish_pair(result_raw, memo_raw)
    print(json.dumps({
        "result_sha256": _sha(result_raw),
        "memo_sha256": _sha(memo_raw),
        "publication_status": publication_status,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
