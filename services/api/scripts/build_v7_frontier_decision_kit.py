#!/usr/bin/env python3
"""Publish the V7 frontier kit with reviewed global-diversification evidence."""

from __future__ import annotations

import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import v7_frontier_decision_kit as v7  # noqa: E402
from scripts import build_v6_frontier_decision_kit as base  # noqa: E402


D4G = base.DOCS / "d4g-stage1-global-composite-result-2026-08-15.json"
D4G_SHA = "7f69d9c875d2e3b095e72a61a70fb01c35259dc0df20503d8087e897d5c909f4"
D4G_REVIEW = base.DOCS / "d4g-stage1-global-composite-terminal-independent-review-2026-08-15.md"
D4G_REVIEW_SHA = "c2affa04ca12c83eda0cba38a9c9fa5d9f25731e10d33ba5da1393d61f3cb36d"
OUTPUT_JSON = base.DOCS / "v7-frontier-convergence-kit-v1-2026-08-15.json"
OUTPUT_MEMO = base.DOCS / "v7-frontier-convergence-kit-v1-2026-08-15.md"


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _global_section(result: dict) -> str:
    lines = [
        "## Netherlands-Investor Global Century Comparator",
        "",
        "The three global panels are separate from the country-local disaster panel. `AVAILABILITY_CONDITIONED` is non-investable, `LAGGED_ADVERSE` is a severe disappearance sensitivity, and `CLEAN_LAGGED` is the bounded 1947-2017 lagged-investable proxy.",
        "",
        "| Panel | Span | Annual observations | Overlapping 7y / max non-overlap | Overlapping 10y / max non-overlap |",
        "|---|---:|---:|---:|---:|",
    ]
    first_point = result["points"][0]
    for panel in ("AVAILABILITY_CONDITIONED", "LAGGED_ADVERSE", "CLEAN_LAGGED"):
        evidence = first_point["global_history"]["panels"][panel]
        seven = evidence["window_sample_structure"]["7"]
        ten = evidence["window_sample_structure"]["10"]
        lines.append(
            f"| {panel} | {evidence['span'][0]}-{evidence['span'][1]} | {evidence['year_count']} | "
            f"{seven['overlapping_window_count']} / {seven['maximum_nonoverlapping_complete_windows']} | "
            f"{ten['overlapping_window_count']} / {ten['maximum_nonoverlapping_complete_windows']} |"
        )
    lines += [
        "",
        "The non-overlapping counts are horizon-capacity upper bounds, not claims of statistically independent observations.",
        "",
        "| Panel | Point | Real return | Real volatility | Max real drawdown | Underwater years | Inflation+3 7y | Inflation+3 10y |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for panel in ("AVAILABILITY_CONDITIONED", "LAGGED_ADVERSE", "CLEAN_LAGGED"):
        for row in result["points"]:
            evidence = row["global_history"]["panels"][panel]
            full = evidence["full_period"]
            seven = evidence["rolling_7y"]["INFLATION_PLUS_3_CLEARANCE"]
            ten = evidence["rolling_10y"]["INFLATION_PLUS_3_CLEARANCE"]
            lines.append(
                f"| {panel} | {row['point_id']} | {_pct(full['annualized_real_return'])} | {_pct(full['annualized_real_volatility'])} | "
                f"{_pct(full['maximum_real_drawdown'])} | {full['longest_real_underwater_years_including_censored']} | "
                f"{_pct(seven['rate'])} [{_pct(seven['bootstrap']['interval'][0])}, {_pct(seven['bootstrap']['interval'][1])}] | "
                f"{_pct(ten['rate'])} [{_pct(ten['bootstrap']['interval'][0])}, {_pct(ten['bootstrap']['interval'][1])}] |"
            )
    lines += [
        "",
        "### Weighting Sensitivity Envelopes",
        "",
        "These ranges span the common-country, 50% USA, and leave-one-country-out variants. They are robustness envelopes, not confidence intervals.",
        "",
        "| Panel | Point | Real return range | Max drawdown range | Inflation+3 10y range |",
        "|---|---|---:|---:|---:|",
    ]
    for panel in ("AVAILABILITY_CONDITIONED", "CLEAN_LAGGED"):
        for row in result["points"]:
            envelope = row["global_history"]["weighting_sensitivity_envelopes"][panel]
            lines.append(
                f"| {panel} | {row['point_id']} | {_pct(envelope['annualized_real_return'][0])} to {_pct(envelope['annualized_real_return'][1])} | "
                f"{_pct(envelope['maximum_real_drawdown'][0])} to {_pct(envelope['maximum_real_drawdown'][1])} | "
                f"{_pct(envelope['inflation_plus_3_rate_10y'][0])} to {_pct(envelope['inflation_plus_3_rate_10y'][1])} |"
            )
    lines += [
        "",
        "Global diversification reduces the country-local catastrophe figures but does not remove long real-wealth drawdowns. The low-risk end remains especially exposed to long underwater periods in these nominal three-asset proxies. Wide intervals and nonzero adjacent regret prevent a dominance claim.",
        "",
    ]
    return "\n".join(lines)


def _memo(result: dict, bindings: dict, result_sha: str) -> str:
    memo = base._memo(result, bindings, result_sha)
    memo = memo.replace("# V6 Seven-Point Frontier: Provisional Decision Kit", "# V7 Seven-Point Frontier: Provisional Decision Kit", 1)
    memo = memo.replace(
        "**Status:** Research only. No risk point is selected. D3 execution evidence, D5 sleeve tests, final convention/tax reconciliation, and the owner's precommitted decision remain pending.",
        "**Status:** Research only. Global-diversification evidence is complete; no risk point is selected. D3 execution evidence, D5 sleeve tests, final convention/tax reconciliation, and the owner's precommitted decision remain pending.",
        1,
    )
    return memo.replace("## Loss Biographies", _global_section(result) + "\n## Country-Local Loss Biographies", 1)


def main() -> None:
    base_result, bindings = base._build()
    if base._sha(D4G.read_bytes()) != D4G_SHA or base._sha(D4G_REVIEW.read_bytes()) != D4G_REVIEW_SHA:
        raise ValueError("D4G result or review hash differs")
    review = D4G_REVIEW.read_bytes()
    if D4G_SHA.encode("ascii") not in review or b"P0 0 / P1 0 / P2 0 / P3 0" not in review:
        raise ValueError("D4G terminal review does not admit the result")
    d4g = json.loads(D4G.read_text())
    result = v7.compose(base_result, d4g)
    bindings = {
        **bindings,
        "d4g_global_result": {"path": str(D4G.relative_to(ROOT)), "sha256": D4G_SHA},
        "d4g_global_terminal_review": {"path": str(D4G_REVIEW.relative_to(ROOT)), "sha256": D4G_REVIEW_SHA},
    }
    result["source_bindings"] = bindings
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, bindings, base._sha(raw)).encode("ascii")
    OUTPUT_JSON.write_bytes(raw)
    OUTPUT_MEMO.write_bytes(memo)
    print(json.dumps({"json_sha256": base._sha(raw), "memo_sha256": base._sha(memo)}, sort_keys=True))


if __name__ == "__main__":
    main()
