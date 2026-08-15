#!/usr/bin/env python3
"""Publish the base-D6 assumption contract without portfolio arithmetic."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d6_base_scenario_robustness as d6  # noqa: E402


V7 = ROOT / "docs/fund/v7-frontier-convergence-kit-v1-2026-08-15.json"
OUTPUT = ROOT / "docs/fund/d6-base-scenario-assumption-contract-v1-2026-08-15.json"
MEMO = ROOT / "docs/fund/d6-base-scenario-assumption-contract-v1-2026-08-15.md"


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


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _publish_pair(contract_raw: bytes, memo_raw: bytes) -> str:
    if OUTPUT.exists() or MEMO.exists():
        if OUTPUT.exists() and MEMO.exists() and OUTPUT.read_bytes() == contract_raw and MEMO.read_bytes() == memo_raw:
            return "ALREADY_IDENTICAL"
        raise FileExistsError("D6 contract publication path already exists or is partial")
    with OUTPUT.open("xb") as handle:
        handle.write(contract_raw)
    with MEMO.open("xb") as handle:
        handle.write(memo_raw)
    return "PUBLISHED_NEW"


def main() -> None:
    v7_raw = V7.read_bytes()
    if _sha(v7_raw) != d6.V7_SOURCE_SHA256:
        raise ValueError("V7 source binding differs")
    v7 = json.loads(v7_raw)
    points = _points(v7)
    composition_sha256 = d6._composition_hash(points)
    if composition_sha256 != d6.FRONTIER_COMPOSITION_SHA256:
        raise ValueError("V7 frontier composition binding differs")
    contract = d6.build_contract()
    raw = d6.canonical_bytes(contract)

    cells = [
        (scenario["scenario_id"], case["case_id"], sleeve, cell["return"])
        for scenario in contract["scenarios"]
        for case in scenario["cases"]
        for sleeve, cell in case["sleeve_assumptions"].items()
    ]
    values = [cell[3] for cell in cells]
    lines = [
        "# D6 Base Scenario Assumption Contract V1",
        "",
        "**Status:** preregistered research assumptions; no portfolio result, ranking, selection, or investment authority.",
        "",
        "This contract freezes one common 12-month EUR-equivalent nominal total-return comparison for the eight accepted narratives. Each lower, point, and upper case is a complete joint six-sleeve vector. The cases are research judgments and sensitivity bounds, not forecasts, probabilities, confidence intervals, or calibrated expected returns.",
        "",
        "Prolonged real stagnation means the first-year market effect of a persistent low-real-growth environment. It does not claim to represent the full multi-year duration. Liquidity crisis likewise records the cumulative return realized within the common 12-month decision horizon and is not an annualization of a three-month loss.",
        "",
        "| Scenario | Equity L/P/U | Nominal bonds L/P/U | Inflation-linked L/P/U | Gold L/P/U | Commodities L/P/U | Cash L/P/U |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for scenario in contract["scenarios"]:
        by_case = {case["case_id"]: case["sleeve_assumptions"] for case in scenario["cases"]}
        row = []
        for sleeve in d6.SLEEVES:
            row.append(" / ".join(_pct(by_case[case][sleeve]["return"]) for case in d6.CASE_IDS))
        lines.append(f"| {scenario['label']} | " + " | ".join(row) + " |")
    lines += [
        "",
        "## Content Sanity",
        "",
        f"- Assumption cells: `{len(cells)}` (required: `144`).",
        f"- Minimum / maximum: `{_pct(min(values))}` / `{_pct(max(values))}`.",
        f"- Sign distribution: negative `{sum(value < 0 for value in values)}`, zero `{sum(value == 0 for value in values)}`, positive `{sum(value > 0 for value in values)}`.",
        f"- First three cells: `{cells[:3]}`.",
        f"- Last three cells: `{cells[-3:]}`.",
        "- Units: decimal cumulative nominal total return over the common 12-month horizon, displayed above as percentages.",
        "- Costs/tax: pre-tax and before instrument-specific implementation or transition costs.",
        "",
        f"- Contract SHA-256: `{_sha(raw)}`",
        f"- Assumption-pack SHA-256: `{d6.ASSUMPTION_PACK_SHA256}`",
        f"- V7 source SHA-256: `{d6.V7_SOURCE_SHA256}`",
        f"- Frontier-composition SHA-256: `{composition_sha256}`",
        "",
        "No cross-scenario average, score, rank, probability, tactical response, allocation, deployment, order, or trade follows from this contract.",
        "",
    ]
    memo_raw = "\n".join(lines).encode("ascii")
    publication_status = _publish_pair(raw, memo_raw)
    print(json.dumps({
        "contract_sha256": _sha(raw),
        "memo_sha256": _sha(memo_raw),
        "frontier_composition_sha256": composition_sha256,
        "publication_status": publication_status,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
