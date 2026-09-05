#!/usr/bin/env python3
"""Build the bounded US fiscal-rate-currency research result."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.us_fiscal_rate_complex_v1 import FOCUS_POINTS, build_result


INPUT = ROOT / "services/api/config/fund_research/us_fiscal_rate_complex_v1.json"
D6 = ROOT / "docs/fund/d6-base-scenario-robustness-result-v1-2026-08-15.json"
OUTPUT = ROOT / "docs/fund/us-fiscal-rate-complex-result-v1-2026-08-29.json"
MEMO = ROOT / "docs/fund/us-fiscal-rate-complex-result-v1-2026-08-29.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pct(value: float) -> str:
    return f"{value:.1%}"


def main() -> int:
    inputs = json.loads(INPUT.read_text(encoding="utf-8"))
    d6 = json.loads(D6.read_text(encoding="utf-8"))
    result = build_result(inputs, d6)
    result["source_bindings"] = {
        INPUT.relative_to(ROOT).as_posix(): digest(INPUT),
        D6.relative_to(ROOT).as_posix(): digest(D6),
    }
    OUTPUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")

    yd = result["yield_decomposition"]
    changes = yd["year_over_year_changes"]
    acm = result["acm_term_premium_decomposition"]
    lines = [
        "# US Fiscal-Rate-Currency Complex Result V1",
        "",
        f"**As of:** {result['as_of_date']}  ",
        f"**Status:** `{result['status']}`  ",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades",
        "",
        "## Measured State",
        "",
        f"The 10-year nominal Treasury yield rose {changes['nominal_10y_bps']:.0f} bp year over year, while the 10-year real yield rose {changes['real_10y_bps']:.0f} bp and nominal-minus-real fell {abs(changes['nominal_minus_real_10y_bps']):.0f} bp. The observed rise is therefore predominantly in the real-yield component, not the simple inflation-compensation residual. Real yield still mixes expected real short rates and real term premium, which this package does not separate.",
        "",
        f"The New York Fed ACM model partly separates that mixture on a matched July month-end basis: its fitted 10-year yield rose {acm['fitted_yield_change_bps']:.1f} bp year over year, comprising {acm['term_premium_change_bps']:.1f} bp of higher estimated term premium and {acm['expected_average_short_rate_change_bps']:.1f} bp of higher expected average short rates. Term premium explains about {acm['term_premium_share_of_fitted_yield_rise']:.0%} of the fitted rise, but the latest observation predates the August buyback event.",
        "",
        f"CBO's supplied baseline moves public debt from {result['fiscal_outlook']['debt_held_by_public_gdp_2026_pct']:.0f}% of GDP in 2026 to {result['fiscal_outlook']['debt_held_by_public_gdp_2036_pct']:.0f}% in 2036, and net interest from ${result['fiscal_outlook']['net_interest_2026_usd_trillion']:.1f}T to ${result['fiscal_outlook']['net_interest_2036_usd_trillion']:.1f}T. That supports a structural fiscal-pressure label. The package lacks post-event term premium plus auction and liquidity evidence needed to label an acute Treasury crisis.",
        "",
        "## Druckenmiller Thesis",
        "",
        "`Let the Bond Market Speak` adds one useful mechanism: Treasury buybacks must be tested as either market-plumbing support or price suppression. His observation that a 5.5% clearing yield is an invoice rather than proof of crisis agrees with this result. The article is a hypothesis source, not return evidence; it creates no portfolio action.",
        "",
        "## Existing D6 Bridge",
        "",
        "The table reuses the already frozen D6 assumption-conditioned cases. Values are 12-month EUR-equivalent nominal returns before tax and implementation costs, not probabilities or forecasts.",
        "",
        "| Point | Productivity point | Deflation point | Stagflation point | Fiscal-dominance point | Liquidity-crisis point | Five-scenario outer range |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    rows = result["scenario_bridge"]
    for point_id in FOCUS_POINTS:
        by_scenario = {row["scenario_id"]: row for row in rows if row["point_id"] == point_id}
        summary = result["focus_point_summary"][point_id]
        lines.append(
            f"| {point_id} | {pct(by_scenario['productivity_upside']['point_return'])} | "
            f"{pct(by_scenario['deflationary_credit_contraction']['point_return'])} | "
            f"{pct(by_scenario['stagflation_positive_stock_bond_correlation']['point_return'])} | "
            f"{pct(by_scenario['fiscal_dominance_currency_debasement']['point_return'])} | "
            f"{pct(by_scenario['liquidity_crisis']['point_return'])} | "
            f"{pct(summary['minimum_lower_return'])} to {pct(summary['maximum_upper_return'])} |"
        )
    lines.extend([
        "",
        "## Research Consequence",
        "",
        "- Keep the strategic frontier and current decision region unchanged pending evidence.",
        "- Widen forward ranges and raise scrutiny of duration, US equity concentration, USD exposure and stock-bond dependence.",
        "- Refresh the now-admitted ACM term premium after August; add auction/liquidity evidence, policy-intervention diagnostics and EUR/USD hedge economics.",
        "- Test nominal bonds by role and duration; the US fiscal thesis does not directly imply removing the fund's EUR sovereign sleeve.",
        "- Treat managed futures as a higher-priority diversifier candidate, but do not let mechanism evidence bypass its product gate.",
        "",
        "## Open Evidence",
        "",
    ])
    lines.extend(f"- {item.replace('_', ' ')}" for item in result["open_data"])
    lines.extend([
        "",
        f"- Result SHA-256: `{digest(OUTPUT)}`",
        f"- Input SHA-256: `{digest(INPUT)}`",
        f"- D6 source SHA-256: `{digest(D6)}`",
        "",
    ])
    MEMO.write_text("\n".join(lines), encoding="ascii")
    print(json.dumps({"output": str(OUTPUT.relative_to(ROOT)), "sha256": digest(OUTPUT)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
