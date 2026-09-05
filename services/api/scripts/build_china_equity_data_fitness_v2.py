#!/usr/bin/env python3
"""Build the CNE1 data-fitness and unblock sequence from owned evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
BIS = PRIVATE / "v22-layer1-bis-selected-panel-v1/normalized/bis-selected-long-panel-v1.csv"
LONG = ROOT / "docs/fund/china-equity-cne1-long-history-result-v1-2026-08-30.json"
OUT = ROOT / "docs/fund/china-equity-cne1-data-fitness-v2-2026-08-30.json"
MEMO = ROOT / "docs/fund/china-equity-cne1-data-fitness-v2-2026-08-30.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    bis = pd.read_csv(BIS, low_memory=False)
    china = bis[(bis["reference_area_name"] == "China") & bis["value"].notna()].copy()
    coverage = {}
    for series_id, frame in china.groupby("selected_series_id"):
        frame = frame.sort_values("period")
        coverage[series_id] = {
            "data_family": frame["data_family"].iloc[0],
            "frequency": frame["frequency"].iloc[0],
            "unit": frame["unit"].iloc[0],
            "first_period": frame["period"].iloc[0],
            "last_period": frame["period"].iloc[-1],
            "observations": len(frame),
            "minimum": float(frame["value"].min()),
            "maximum": float(frame["value"].max()),
            "last_three": [
                {"period": row.period, "value": float(row.value)}
                for row in frame.tail(3).itertuples()
            ],
            "vintage_classification": frame["data_vintage_classification"].iloc[0],
        }

    long = json.loads(LONG.read_text(encoding="ascii"))
    result = {
        "artifact": "china_equity_cne1_data_fitness_v2",
        "as_of": "2026-08-30",
        "authority": {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")},
        "source_hashes": {"bis_selected_panel": digest(BIS), "long_history_result": digest(LONG)},
        "owned_china_macro_coverage": coverage,
        "evidence_roles": [
            {
                "input": "MSCI China, ACWI IMI, ACWI ex China IMI and share-class indexes",
                "state": "AVAILABLE",
                "permitted_role": "long-history discovery, observed market-weight control, stress and fixed-dose frontier research",
                "prohibited_inference": "PIT forecast skill, exact ETF costs, tax or implementation",
            },
            {
                "input": "MSCI China Value and China Quality index histories",
                "state": "AVAILABLE_DISCOVERY_ONLY",
                "permitted_role": "factor-mechanism falsification and implementation-census nomination",
                "prohibited_inference": "direct-stock QV evidence or owner-eligible vehicle admission",
            },
            {
                "input": "BIS China credit, debt service, property and effective-exchange-rate histories",
                "state": "AVAILABLE_CURRENT_VINTAGE_ONLY",
                "permitted_role": "structural state, scenario severity and revision-sensitivity research",
                "prohibited_inference": "strict historical information-set forecasting without archived vintages",
            },
            {
                "input": "historical China index valuation ratios known at each decision date",
                "state": "BLOCKED",
                "minimum_unlock": "monthly or quarterly dividend yield, trailing/forward earnings yield and book-to-price snapshots with observation and availability dates",
                "acceptable_routes": [
                    "licensed MSCI historical index ratios",
                    "licensed FactSet, Bloomberg or LSEG country-index valuation history",
                    "MacroMicro series 20696 (monthly MSCI China P/E) after owner-account terms and CSV entitlement are confirmed",
                    "verified monthly factsheet archive with dated publication snapshots",
                ],
                "discovery_only_proxies": [
                    "Shanghai Stock Exchange weighted-average monthly P/E from 1996-08",
                    "CSI 300 monthly P/E from 2005",
                ],
                "proxy_warning": "mainland-only valuation does not match the offshore-heavy MSCI China return universe and cannot silently become the primary signal",
                "not_acceptable": "today's valuation projected backward or reconstructed from current constituents",
            },
            {
                "input": "survivorship-complete China company PIT fundamentals and investability",
                "state": "BLOCKED",
                "minimum_unlock": "dead securities, filing availability, A/H links, suspensions, Stock Connect and foreign-ownership history",
                "decision": "not required before the cheaper index-factor route is exhausted",
            },
        ],
        "completed_findings": {
            "observed_control": "complete; no backward use of today's SPYI China weight",
            "large_fixed_country_weight": "failed; none of nine 10%-20% cells improved CAGR or return/risk",
            "small_fixed_country_weight": "0%-5% is economically close to the observed market-weight control",
            "factor_mechanism": "China Value/Quality improves standalone long-history return/risk, but complete-portfolio benefit is small in the implementation-era overlap",
            "adaptive_rule": "not yet tested because historical valuation and true historical information-set inputs are incomplete",
        },
        "unblock_sequence": [
            "Freeze the completed observed-control and factor-index discovery results.",
            "Acquire the minimum dated historical China valuation panel; do not buy stock-level data yet.",
            "Run revision sensitivity on lagged BIS macro inputs and exclude any field whose signal changes materially under plausible revisions.",
            "Preregister one coarse annual or quarterly 0%-5% China dose rule using valuation plus robust macro state, with 1- and 3-year relative outcomes versus ACWI ex China.",
            "Run one walk-forward test against observed market weight, fixed 0%, fixed 2.5%, fixed 5% and climatology; report effective independent samples and retire the question after one shot.",
            "Only if that rule survives, qualify exact UCITS decomposition products and collect D3-style implementation evidence.",
            "Separately census owner-eligible China value/quality expressions; consider paid direct-stock QV data only if index expressions cannot implement the surviving mechanism.",
        ],
        "stop_condition": "Without dated historical valuation observations, the adaptive test stops before outcome access; current-vintage macro alone is insufficient.",
        "long_history_summary": long["summary"],
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")

    lines = [
        "# China Equity CNE1 Data Fitness V2", "", "**Date:** 2026-08-30  ",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades", "",
        "## Decision", "",
        "China outcome history and the correct historical market-weight controls are no longer blocked. The remaining "
        "blocker is the historical information set needed to test an adaptive 0%-5% China dose without hindsight.", "",
        "| Layer | State | What it can answer |", "|---|---|---|",
        "| Broad and share-class return history | Available | Country behavior, stress, observed market weight and fixed doses |",
        "| China Value and Quality index history | Available, discovery only | Whether a factor mechanism is worth an implementation census |",
        "| BIS credit/property/currency history | Available, current vintage | Structural state and scenario severity, with revision caveat |",
        "| Historical valuation snapshots | Blocked | Whether cheapness known at the time improved 1-3 year relative outcomes |",
        "| Direct-stock PIT fundamentals | Blocked, deferred | Whether a stock-level China QV portfolio can be constructed honestly |", "",
        "## Owned Macro Coverage", "",
        "| Series | Actual coverage | Observations | Latest |", "|---|---:|---:|---:|",
    ]
    for series_id, item in sorted(coverage.items()):
        latest = item["last_three"][-1]
        lines.append(f"| {series_id} | {item['first_period']} to {item['last_period']} | {item['observations']} | {latest['value']:.2f} {item['unit']} |")
    lines.extend([
        "", "Every BIS series is classified `current_vintage_history_only_not_point_in_time`. These values may be "
        "lagged and revision-stressed for discovery, but they cannot be represented as the exact information an investor "
        "saw historically.", "", "## Next Gate", "",
        "Acquire only a dated monthly or quarterly China valuation panel: dividend yield, earnings yield and book-to-price "
        "with observation and availability dates. Then preregister one coarse 0%-5% annual or quarterly dose rule and one "
        "walk-forward attempt. MacroMicro series 20696 is an exact monthly MSCI China P/E candidate, but its CSV requires "
        "an account and accepted data terms. Shanghai and CSI 300 histories are fallback discovery proxies only because they "
        "do not represent the offshore-heavy broad China index. Stock-level China data is deliberately deferred until this "
        "cheaper country/factor question is retired.",
    ])
    MEMO.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(json.dumps({"macro_series": len(coverage), "blocking_input": "historical_china_valuation_snapshots"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
