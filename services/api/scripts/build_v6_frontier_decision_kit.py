#!/usr/bin/env python3
"""Publish the public-only V6 frontier convergence kit and owner memo."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import v6_frontier_decision_kit as kit  # noqa: E402


DOCS = ROOT / "docs/fund"
INPUTS = {
    "d1_modern": ("v6-modern-seven-point-v2-d1-public-result-2026-08-15.json", "ad636f126aa06d1c62669a0bb8167915e3963cecd3e77c6df21c352450701933"),
    "d2_modern": ("v6-modern-seven-point-v2-d2-public-result-2026-08-15.json", "842c3ff90dac37b95d51e67cb56e95c5004c9d6bcde35913c284825d2a5cc196"),
    "d4_deep_history": ("d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json", "676591624dba1a721fe5b3a363be5003c15a696050b1ce19cf1a3ae3adf0b360"),
    "modern_receipt": ("v6-modern-seven-point-v2-public-receipt-2026-08-15.json", "541165e65d2bfa0d542b69a76f9da03ef4f89080a55c092f10bf858d57d22480"),
    "modern_terminal_review": ("v6-modern-seven-point-v2-terminal-independent-review-2026-08-15.md", "011ffcbeabe7243faecef922db5d5ec4ee8a641e90aabbaad019a1010f176cbc"),
    "d4_receipt": ("d4-v6-seven-point-deep-history-v3-public-receipt-2026-08-15.json", "5abe1e5d21a1b770aa87cbf09f362b5983451b2061546d4ceead8c4305d796f1"),
    "d4_terminal_review": ("d4-v6-seven-point-v3-terminal-independent-review-2026-08-15.md", "76f49ff2a8c860f961ceff9e07d78d8f9bea2e18e4d5821caf9fffc144023d16"),
    "rational_weight_declaration": ("v6-modern-seven-point-ledger-preregistration-2026-08-15.md", "37e5b2872d932aa4b5dca0b17d4d8963c67a55e888a332f415fe32a7f7e0358c"),
    "d3b_readiness": ("strategic-instrument-transition-d3b-readiness-2026-08-14.json", "646badd07ae1e78eb7dcccb43a3c3d7d9b89c48cb2139415b49de53c47e70c1d"),
    "d3c_readiness": ("strategic-instrument-transition-d3c-readiness-2026-08-14.json", "132a32ff425936b6916de2f81e62f17020f37b41dd45b7309e0d3b5783a2f606"),
}
OUTPUT_JSON = DOCS / "v6-frontier-convergence-kit-v1-2026-08-15.json"
OUTPUT_MEMO = DOCS / "v6-frontier-convergence-kit-v1-2026-08-15.md"
DECLARED_RATIONAL_WEIGHTS = {
    "R04": ((2, 13), (12, 65), (6, 65), (4, 65), (2, 65), (31, 65)),
    "R06": ((3, 13), (18, 65), (9, 65), (6, 65), (3, 65), (14, 65)),
    "R08": ((23, 60), (7, 30), (7, 60), (1, 10), (1, 20), (7, 60)),
    "R10": ((119, 220), (39, 220), (17, 220), (17, 220), (1, 20), (17, 220)),
    "R12": ((27, 40), (17, 120), (1, 24), (1, 20), (1, 24), (1, 20)),
    "R14": ((31, 40), (13, 120), (1, 120), (1, 20), (1, 120), (1, 20)),
    "R16": ((13, 15), (1, 15), (0, 1), (1, 30), (0, 1), (1, 30)),
}


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_bound(name: str) -> tuple[dict[str, Any], dict[str, str]]:
    filename, expected = INPUTS[name]
    path = DOCS / filename
    raw = path.read_bytes()
    actual = _sha(raw)
    if actual != expected:
        raise ValueError(f"{name} SHA-256 differs: {actual}")
    return json.loads(raw), {"path": f"docs/fund/{filename}", "sha256": actual}


def _bind_only(name: str) -> tuple[bytes, dict[str, str]]:
    filename, expected = INPUTS[name]
    path = DOCS / filename
    raw = path.read_bytes()
    actual = _sha(raw)
    if actual != expected:
        raise ValueError(f"{name} SHA-256 differs: {actual}")
    return raw, {"path": f"docs/fund/{filename}", "sha256": actual}


def _validate_declared_weights() -> None:
    expected = {
        point: tuple(float(numerator) / float(denominator) for numerator, denominator in fractions)
        for point, fractions in DECLARED_RATIONAL_WEIGHTS.items()
    }
    if tuple(expected) != kit.POINT_IDS or expected != kit.modern.POINT_WEIGHTS:
        raise ValueError("published weights differ from the authenticated rational declaration")


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _median(row: dict[str, Any]) -> float:
    return row["median"]


def _range(row: dict[str, Any]) -> str:
    return f"{_pct(row['minimum_lower'])}-{_pct(row['maximum_upper'])}"


def _rate_with_interval(row: dict[str, Any]) -> str:
    low, high = row["bootstrap_interval"]
    return f"{_pct(row['equal_country_rate'])} [{_pct(low)}, {_pct(high)}]"


def _memo(result: dict[str, Any], bindings: dict[str, Any], result_sha: str) -> str:
    lines = [
        "# V6 Seven-Point Frontier: Provisional Decision Kit",
        "",
        "**Status:** Research only. No risk point is selected. D3 execution evidence, D5 sleeve tests, final convention/tax reconciliation, and the owner's precommitted decision remain pending.",
        "",
        "## Evidence Boundary",
        "",
        "The modern and century-history estimates are deliberately shown side by side, not blended. The modern sample has one unique economic path per frontier point; its 135 identifiers are duplicates during the analysis window. It supplies 45 overlapping seven-year starts and nine overlapping ten-year starts, but at most one non-overlapping complete window at either horizon. The century panel has 16 analytical country clusters, 2,008 overlapping seven-year country-windows, and 1,930 overlapping ten-year country-windows. No overlapping-window count is an independent sample size.",
        "",
        "The century study uses generic, non-PIT country proxies. Inflation-linked bonds map to nominal sovereign bonds; gold, broad commodities, and cash map to bills. It informs stress and base rates, not actual six-sleeve performance, instrument forecasts, or selection.",
        "",
        "`R08`-`R12` is a provisional knee region for further comparison only: the point estimates flatten while losses deepen, but the uncertainty ranges overlap and no point is preferred.",
        "",
        "## Exact Six-Sleeve Composition",
        "",
        "| Point | Global equity | Nominal bonds | Inflation-linked bonds | Gold | Commodities | Cash |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["points"]:
        lines.append(f"| {row['point_id']} | " + " | ".join(_pct(value) for value in row["exact_six_sleeve_weights"]) + " |")
    lines += [
        "",
        "## Frontier",
        "",
        "| Point | Modern return | Modern vol | Modern max drawdown | Modern real return | Modern inflation+3 (7y / 10y; descriptive) | Century inflation+3 (7y / 10y; 95% clustered interval) | Century median / worst real drawdown | Worst fixed shock | D3 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in result["points"]:
        modern = row["modern"]
        deep = row["deep_history"]
        clearance = modern["inflation_plus_3_clearance"]
        deep7 = deep["base_rates"]["7"]["INFLATION_PLUS_3_CLEARANCE"]
        deep10 = deep["base_rates"]["10"]["INFLATION_PLUS_3_CLEARANCE"]
        full = deep["full_history"]["deepest_real_drawdown"]
        shock = min(item["distribution"]["median"] for item in modern["fixed_signed_shocks"].values())
        lines.append(
            f"| {row['point_id']} | {_pct(_median(modern['nominal_return']))} | {_pct(_median(modern['annualized_volatility']))} | "
            f"{_pct(-_median(modern['maximum_drawdown_magnitude']))} | {_pct(modern['eur_real_return']['full_period']['median'])} | "
            f"{_pct(clearance['rolling_84m']['descriptive_total_share'])} / {_pct(clearance['rolling_120m']['descriptive_total_share'])} | "
            f"{_rate_with_interval(deep7)} / {_rate_with_interval(deep10)} | {_pct(full['median'])} / {_pct(full['minimum'])} | {_pct(shock)} | Pending |"
        )
    lines += [
        "",
        "Modern hurdle rates above are descriptive observations from one economic path. The 45 and nine starts overlap; `0%` and `100%` do not imply precise probabilities.",
        "",
        "## Modern Conditional Envelopes",
        "",
        "These D1B ranges combine the frozen 6-, 12-, and 24-month block-length sensitivities. They are conditional historical envelopes, not forecasts.",
        "",
        "| Point | Nominal return | Volatility | Drawdown magnitude |",
        "|---|---:|---:|---:|",
    ]
    for row in result["points"]:
        envelope = row["modern"]["conditional_bootstrap_envelope"]
        lines.append(
            f"| {row['point_id']} | {_range(envelope['pre_tax_nominal_geometric_return']['conservative_reduction'])} | "
            f"{_range(envelope['annualized_volatility']['conservative_reduction'])} | "
            f"{_range(envelope['maximum_drawdown_magnitude']['conservative_reduction'])} |"
        )
    lines += ["", "## Loss Biographies", ""]
    for row in result["points"]:
        lines.append(f"**{row['point_id']}.** {row['loss_biography']}")
        lines.append("")
    lines += [
        "## Adjacent-Point Regret",
        "",
        "| Move | Modern higher-risk underperformance | Century higher-risk underperformance | Modern worst wealth difference per EUR100 | Century worst wealth difference per EUR100 |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in result["adjacent_regret"]:
        recent = row["modern_nine_start_dates"]
        deep = row["deep_history_1930_windows"]
        lines.append(
            f"| {row['pair_id']} | {_pct(recent['higher_risk_underperformance_rate'])} | {_pct(deep['higher_risk_underperformance_rate'])} | "
            f"{recent['worst_wealth_difference_per_100']:.2f} | {deep['worst_wealth_difference_per_100']:.2f} |"
        )
    lines += [
        "",
        "The recent window favors every adjacent increase in risk, while century evidence records meaningful periods when each higher-risk neighbor lost. That conflict is evidence to preserve, not a reason to choose a winner early.",
        "",
        "## Still Required",
        "",
    ]
    lines.extend(f"- {item}" for item in result["remaining_before_owner_decision"])
    lines += [
        "",
        "## Reproducibility",
        "",
        f"- Decision-kit JSON SHA-256: `{result_sha}`",
    ]
    lines.extend(f"- {name}: `{binding['sha256']}`" for name, binding in bindings.items())
    lines += ["", "No selection, allocation, deployment, order, or trade authority is created by this memo.", ""]
    return "\n".join(lines)


def _build() -> tuple[dict[str, Any], dict[str, Any]]:
    d1, d1_binding = _read_bound("d1_modern")
    d2, d2_binding = _read_bound("d2_modern")
    d4, d4_binding = _read_bound("d4_deep_history")
    modern_receipt, modern_receipt_binding = _read_bound("modern_receipt")
    d4_receipt, d4_receipt_binding = _read_bound("d4_receipt")
    d3b, d3b_binding = _read_bound("d3b_readiness")
    d3c, d3c_binding = _read_bound("d3c_readiness")
    modern_review, modern_review_binding = _bind_only("modern_terminal_review")
    d4_review, d4_review_binding = _bind_only("d4_terminal_review")
    _, weight_binding = _bind_only("rational_weight_declaration")
    _validate_declared_weights()
    if modern_receipt.get("d1_public_sha256") != d1_binding["sha256"] or modern_receipt.get("d2_public_sha256") != d2_binding["sha256"]:
        raise ValueError("modern receipt does not bind D1 and D2")
    if d4_receipt.get("aggregate_sha256") != d4_binding["sha256"] or d4_receipt.get("terminal_status") != "completed":
        raise ValueError("D4 receipt does not bind a completed aggregate")
    if modern_receipt_binding["sha256"].encode("ascii") not in modern_review or b"P0 0 / P1 0" not in modern_review:
        raise ValueError("modern terminal review does not admit the receipt")
    if d4_receipt_binding["sha256"].encode("ascii") not in d4_review or b"P0 0 / P1 0" not in d4_review:
        raise ValueError("D4 terminal review does not admit the receipt")
    bindings = {
        "d1_modern": d1_binding,
        "d2_modern": d2_binding,
        "d4_deep_history": d4_binding,
        "modern_receipt": modern_receipt_binding,
        "modern_terminal_review": modern_review_binding,
        "d4_receipt": d4_receipt_binding,
        "d4_terminal_review": d4_review_binding,
        "rational_weight_declaration": weight_binding,
        "d3b_readiness": d3b_binding,
        "d3c_readiness": d3c_binding,
    }
    result = kit.compose(d1, d2, d4, d3b, d3c)
    result["source_bindings"] = bindings
    return result, bindings


def main() -> None:
    result, bindings = _build()
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, bindings, _sha(raw)).encode("ascii")
    OUTPUT_JSON.write_bytes(raw)
    OUTPUT_MEMO.write_bytes(memo)
    print(json.dumps({"json": str(OUTPUT_JSON), "json_sha256": _sha(raw), "memo": str(OUTPUT_MEMO), "memo_sha256": _sha(memo)}, sort_keys=True))


if __name__ == "__main__":
    main()
