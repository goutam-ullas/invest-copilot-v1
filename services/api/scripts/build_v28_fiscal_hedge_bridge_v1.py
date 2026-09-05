#!/usr/bin/env python3
"""Acquire the bounded Treasury auction panel and build the V28 hedge bridge."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v28_fiscal_hedge_bridge_v1 import FOCUS_POINTS, build_result


CONFIG = ROOT / "services/api/config/fund_research/v28_fiscal_hedge_bridge_v1.json"
D6 = ROOT / "docs/fund/d6-base-scenario-robustness-result-v1-2026-08-15.json"
OUTPUT = ROOT / "docs/fund/v28-fiscal-hedge-bridge-result-v1-2026-08-29.json"
MEMO = ROOT / "docs/fund/v28-fiscal-hedge-bridge-result-v1-2026-08-29.md"
API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
FIELDS = (
    "record_date,cusip,security_type,security_term,auction_date,reopening,"
    "inflation_index_security,high_yield,bid_to_cover_ratio,offering_amt,"
    "total_tendered,total_accepted,primary_dealer_accepted,direct_bidder_accepted,"
    "indirect_bidder_accepted"
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def acquire_auctions() -> list[dict]:
    query = urlencode({
        "fields": FIELDS,
        "filter": "auction_date:gte:2024-01-01,security_term:in:(10-Year,30-Year),inflation_index_security:eq:No",
        "sort": "auction_date",
        "page[size]": "200",
    })
    with urlopen(f"{API}?{query}", timeout=20) as response:
        if response.status != 200:
            raise RuntimeError(f"Treasury API returned {response.status}")
        payload = json.loads(response.read())
    rows = payload.get("data")
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("Treasury auction response differs")
    numeric_fields = (
        "high_yield", "bid_to_cover_ratio", "offering_amt", "total_tendered",
        "total_accepted", "primary_dealer_accepted", "direct_bidder_accepted",
        "indirect_bidder_accepted",
    )
    for row in rows:
        for field in numeric_fields:
            try:
                row[field] = float(row[field])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Treasury auction {field} differs") from exc
    return rows


def _pct(value: float) -> str:
    return f"{value:.1%}"


def main() -> int:
    inputs = json.loads(CONFIG.read_text(encoding="utf-8"))
    d6 = json.loads(D6.read_text(encoding="utf-8"))
    result = build_result(inputs, d6, acquire_auctions())
    result["source_bindings"] = {
        CONFIG.relative_to(ROOT).as_posix(): digest(CONFIG),
        D6.relative_to(ROOT).as_posix(): digest(D6),
        inputs["spyi_holdings_path"]: digest(ROOT / inputs["spyi_holdings_path"]),
    }
    OUTPUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")

    auction = result["treasury_auction_diagnostics"]
    fx = result["fx_hedge_economics"]
    lines = [
        "# V28 Fiscal, Currency, and Hedge Bridge Result V1",
        "",
        f"**As of:** {result['as_of_date']}  ",
        f"**Status:** `{result['status']}`  ",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades",
        "",
        "## Conclusion",
        "",
        "The evidence still supports structural US fiscal pressure, but it does not establish an acute Treasury-market crisis. The latest benchmark auctions do not show a collapse in bid-to-cover or a forced dealer absorption signal within the bounded 2024-2026 panel. This is not a full liquidity test because when-issued tails and secondary-market spreads are absent.",
        "",
        "Treasury's larger long-end buyback program is announcement-only as of this package: the increase begins on 9 September 2026. Its execution effect therefore remains time-gated.",
        "",
        "## Auction Demand",
        "",
        "| Term | Latest auction | Bid/cover | Percentile | Primary dealer share | Dealer-share percentile |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for term in ("10-Year", "30-Year"):
        row = auction["by_term"][term]
        latest = row["latest"]
        lines.append(
            f"| {term} | {latest['auction_date']} | {latest['bid_to_cover']:.2f} | {_pct(row['latest_bid_to_cover_percentile'])} | {_pct(latest['primary_dealer_share'])} | {_pct(row['latest_primary_dealer_share_percentile'])} |"
        )
    lines += [
        "",
        "Percentiles are descriptive ranks within only the 2024-2026 same-term sample. They are not crisis thresholds.",
        "",
        "## US Concentration Proxy",
        "",
        "SPYI is 62.8% US by country of risk. The frozen regional challenger is 65% US, and the QV candidate is a US-only research universe. Country of risk is not exact USD sensitivity, revenue exposure, or currency delta.",
        "",
        "| Point | Equity | SPYI/Q0 US total | QV Q10 | QV Q20 | QV Q30 | QV Q50 | Regional challenger |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["equity_country_exposure"]["matrix"]:
        doses = {item["qv_dose_of_equity"]: item["total_portfolio_us_country_proxy"] for item in row["qv_doses"]}
        lines.append(
            f"| {row['point_id']} | {_pct(row['equity_weight'])} | {_pct(doses[0.0])} | {_pct(doses[0.1])} | {_pct(doses[0.2])} | {_pct(doses[0.3])} | {_pct(doses[0.5])} | {_pct(row['challenger_total_portfolio_us_country_proxy'])} |"
        )
    lines += [
        "",
        "## Currency Hedge Economics",
        "",
        f"The latest admitted short-rate-differential proxy implies about {fx['indicative_annual_drag_to_hedge_usd_into_eur_pct']:.2f}% a year to hedge USD exposure into EUR ({fx['usd_overnight_pct']:.3f}% SOFR on {fx['usd_observation_date']} less {fx['eur_overnight_pct']:.3f}% euro short-term rate on {fx['eur_observation_date']}). This is not an executable forward quote and excludes basis, fees, and roll slippage.",
        "",
        "## Sovereign Duration Roles",
        "",
        "| Role | Instrument | YTM | Duration | +100 bp first-year approximation | -100 bp first-year approximation | Research status |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for row in result["sovereign_duration_roles"]:
        shocks = {item["yield_shock_bps"]: item for item in row["one_year_rate_shock_approximation"]}
        status = "scenario candidate"
        if "long-duration" in row["currency_role"]:
            status = "not admitted as frontier shifter"
        lines.append(
            f"| {row['currency_role']} | {row['instrument']} | {row['ytm_pct']:.2f}% | {row['duration_years']:.2f}y | {shocks[100]['carry_plus_price_effect_pct']:.2f}% | {shocks[-100]['carry_plus_price_effect_pct']:.2f}% | {status} |"
        )
    lines += [
        "",
        "The duration approximation is YTM minus duration times the yield change. It omits convexity, defaults, roll-down, tax, tracking difference, and trading cost.",
        "",
        "## Frontier Loss Biographies",
        "",
        "| Point | Fiscal dominance | Stagflation | Liquidity crisis | Deflation | Productivity | Outer assumption envelope |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["scenario_biographies"]:
        cases = row["cases"]
        lines.append(
            f"| {row['point_id']} | {_pct(cases['fiscal_dominance_currency_debasement']['portfolio_return'])} | {_pct(cases['stagflation_positive_stock_bond_correlation']['portfolio_return'])} | {_pct(cases['liquidity_crisis']['portfolio_return'])} | {_pct(cases['deflationary_credit_contraction']['portfolio_return'])} | {_pct(cases['productivity_upside']['portfolio_return'])} | {_pct(row['outer_assumption_range']['minimum'])} to {_pct(row['outer_assumption_range']['maximum'])} |"
        )
    lines += [
        "",
        "These are frozen D6 one-year assumption-conditioned cases, not probabilities or forecasts. Gold, commodities, cash, linkers, and nominal bonds hedge different failure modes; none is a universal US-debt-crisis hedge. Higher-risk points remain more exposed to equity-led liquidity losses, while lower-risk points carry more nominal-duration and inflation vulnerability.",
        "",
        "## Remaining Evidence",
        "",
        "- Observe actual long-end buyback operations after 9 September and add secondary-liquidity measures.",
        "- Acquire when-issued auction tails before making a stronger auction-quality claim.",
        "- Obtain executable EUR/USD forward quotes and measure realized roll costs before admitting a hedge ratio.",
        "- Treat company country of risk as a concentration proxy, not as exact economic currency exposure.",
    ]
    MEMO.write_text("\n".join(lines) + "\n", encoding="ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
