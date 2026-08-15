#!/usr/bin/env python3
"""Build the preregistered D4G Netherlands-investor global research panels."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d4g_global_composite as d4g  # noqa: E402
from app.fund_policy.d4g_global_feasibility import REQUIRED_FIELDS  # noqa: E402


SOURCE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
SOURCE_SHA = "b0ebb74a8d1b5b1bc9033fc46a6dcc578736afff8ce1e1086b7840f2649e79b3"
STAGE0 = ROOT / "docs/fund/d4g-stage0-global-composite-feasibility-result-2026-08-15.json"
STAGE0_SHA = "55a0958509139f1380a41b04eeadce5fe76c0941d85cc49024fc9f232ad53b71"
STAGE0_REVIEW = ROOT / "docs/fund/d4g-stage0-global-composite-feasibility-terminal-independent-review-2026-08-15.md"
STAGE0_REVIEW_SHA = "f72a1b5040eb8be03b7589d2395d4887bc329c3297c3e46a7b07cf325f2fb7ca"
D4_RESULT = ROOT / "docs/fund/d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json"
D4_RESULT_SHA = "676591624dba1a721fe5b3a363be5003c15a696050b1ce19cf1a3ae3adf0b360"
PREREGISTRATION = ROOT / "docs/fund/d4g-stage1-global-composite-preregistration-2026-08-15.md"
PREREGISTRATION_SHA = "39a4093ef3987eed60d91f83e380d2db34a2cf3b0fee86a8a627940a3dbd8358"
OUTPUT = ROOT / "docs/fund/d4g-stage1-global-composite-result-2026-08-15.json"
MEMO = ROOT / "docs/fund/d4g-stage1-global-composite-result-2026-08-15.md"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check(path: Path, expected: str) -> None:
    actual = _sha(path)
    if actual != expected:
        raise ValueError(f"{path.name} SHA-256 differs: {actual}")


def _records() -> list[dict]:
    frame = pd.read_stata(SOURCE, columns=list(REQUIRED_FIELDS), convert_categoricals=False)
    frame = frame.where(pd.notna(frame), None)
    return [{field: row[field] for field in REQUIRED_FIELDS} for row in frame.to_dict("records")]


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _memo(result: dict, result_sha: str) -> str:
    lines = [
        "# D4G Stage 1: Netherlands-Investor Global Century Comparator",
        "",
        "**Status:** Research complete; no risk point selected.",
        "",
        "Three panels remain separate: `AVAILABILITY_CONDITIONED` is a non-investable full-history diversification diagnostic; `LAGGED_ADVERSE` assigns preregistered severe losses to disappearing held observations; `CLEAN_LAGGED` is the 1947-2017 bounded lagged-investable panel. All are unhedged Netherlands-base, non-PIT, three-asset proxies.",
    ]
    for panel_name, panel in result["panels"].items():
        lines += [
            "",
            f"## {panel_name}",
            "",
            f"Years: {panel['first_year']}-{panel['last_year']} ({panel['year_count']}); adverse assignments: {panel['adverse_assignment_count']}.",
            "",
            "| Point | Real return | Real volatility | Max real drawdown | Underwater years | Inflation+3 7y | Inflation+3 10y |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for point, metrics in panel["points"].items():
            seven = panel["windows"]["7"]["points"][point]["INFLATION_PLUS_3_CLEARANCE"]
            ten = panel["windows"]["10"]["points"][point]["INFLATION_PLUS_3_CLEARANCE"]
            lines.append(
                f"| {point} | {_pct(metrics['annualized_real_return'])} | {_pct(metrics['annualized_real_volatility'])} | "
                f"{_pct(metrics['maximum_real_drawdown'])} | {metrics['longest_real_underwater_years_including_censored']} | "
                f"{_pct(seven['rate'])} [{_pct(seven['bootstrap']['interval'][0])}, {_pct(seven['bootstrap']['interval'][1])}] | "
                f"{_pct(ten['rate'])} [{_pct(ten['bootstrap']['interval'][0])}, {_pct(ten['bootstrap']['interval'][1])}] |"
            )
    lines += [
        "",
        "## Interpretation Boundary",
        "",
        "These panels test how cross-country diversification changes generic century proxy evidence. They do not reconstruct gold, commodities, inflation-linked bonds, taxes, costs, controls, or historical real-time index membership. The bootstrap ranges are serial-dependence sensitivities on one global path, not forecast confidence intervals.",
        "",
        f"Result SHA-256: `{result_sha}`",
        "",
        "No selection, candidate admission, allocation, deployment, orders, or trades are authorized.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    for path, expected in ((SOURCE, SOURCE_SHA), (STAGE0, STAGE0_SHA), (STAGE0_REVIEW, STAGE0_REVIEW_SHA), (D4_RESULT, D4_RESULT_SHA), (PREREGISTRATION, PREREGISTRATION_SHA)):
        _check(path, expected)
    stage0 = json.loads(STAGE0.read_text())
    if stage0.get("status") != "FEASIBLE_WITH_BOUNDED_PERIOD_AND_ATTRITION_SENSITIVITY":
        raise ValueError("Stage 0 does not authorize this bounded successor")
    d4_result = json.loads(D4_RESULT.read_text())
    result = d4g.construct(_records(), d4_result["proxy_weights"])
    result["bindings"] = {
        "source_sha256": SOURCE_SHA,
        "stage0_sha256": STAGE0_SHA,
        "stage0_review_sha256": STAGE0_REVIEW_SHA,
        "d4_result_sha256": D4_RESULT_SHA,
        "preregistration_sha256": PREREGISTRATION_SHA,
    }
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, hashlib.sha256(raw).hexdigest()).encode("ascii")
    OUTPUT.write_bytes(raw)
    MEMO.write_bytes(memo)
    print(json.dumps({"result_sha256": hashlib.sha256(raw).hexdigest(), "memo_sha256": hashlib.sha256(memo).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
