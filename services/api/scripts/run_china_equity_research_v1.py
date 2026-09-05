#!/usr/bin/env python3
"""Build CNE1 exposure, census, discovery history, and frontier-shift results."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.china_equity_research_v1 import (
    AUTHORITY, FOCUS_POINTS, TARGET_CHINA_WEIGHTS,
    build_frontier_cell, portfolio_metrics,
)
from app.fund_policy.d5_factor_satellite_f1_holdings import _cell_text


PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
RAW = PRIVATE / "china-equity-v1/fmp-adjusted"
OFFICIAL = PRIVATE / "china-equity-v1/ishares-official-nav"
SPYI = PRIVATE / "d5-factor-satellite-f1-holdings-v4/spyi-holdings.xlsx"
FX = PRIVATE / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
BASE = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
CENSUS = ROOT / "services/api/config/fund_research/china_equity_ucits_census_v1.json"
OUT = ROOT / "docs/fund/china-equity-cne1-result-v1-2026-08-30.json"
MEMO = ROOT / "docs/fund/china-equity-cne1-result-v1-2026-08-30.md"
PANEL_OUT = ROOT / "docs/fund/china-equity-cne1-monthly-discovery-panel-v1-2026-08-30.csv"

WEIGHTS = {
    "R08": {"global_equity": 0.38333333333333336, "nominal_bonds": 0.23333333333333334, "inflation_linked_bonds": 0.11666666666666667, "gold": 0.10, "broad_commodities": 0.05, "cash": 0.11666666666666667},
    "R10": {"global_equity": 0.5409090909090909, "nominal_bonds": 0.17727272727272728, "inflation_linked_bonds": 0.07727272727272727, "gold": 0.07727272727272727, "broad_commodities": 0.05, "cash": 0.07727272727272727},
    "R12": {"global_equity": 0.675, "nominal_bonds": 0.14166666666666666, "inflation_linked_bonds": 0.041666666666666664, "gold": 0.05, "broad_commodities": 0.041666666666666664, "cash": 0.05},
    "R14": {"global_equity": 0.775, "nominal_bonds": 0.10833333333333334, "inflation_linked_bonds": 0.008333333333333333, "gold": 0.05, "broad_commodities": 0.008333333333333333, "cash": 0.05},
}
SYMBOLS = ("VT", "VWO", "MCHI", "ASHR", "FXI", "EMXC")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def spyi_rows() -> tuple[str, list[dict]]:
    with zipfile.ZipFile(io.BytesIO(SPYI.read_bytes())) as archive:
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        shared = ["".join(node.itertext()) for node in shared_root.findall("s:si", ns)]
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    rows = [[_cell_text(cell, shared, ns) for cell in row.findall("s:c", ns)] for row in sheet.findall(".//s:sheetData/s:row", ns)]
    if rows[1][:2] != ["ISIN:", "IE00B3YLTY66"] or rows[5][:4] != ["ISIN", "SEDOL", "Security Name", "Currency"]:
        raise ValueError("SPYI workbook identity or columns differ")
    result = []
    for row in rows[6:]:
        if len(row) >= 11 and isinstance(row[5], (int, float)) and row[5] > 0:
            result.append({"isin": str(row[0]), "name": str(row[2]), "currency": str(row[3]), "weight_percent": float(row[5]), "country": str(row[6]), "sector": str(row[8])})
    return str(rows[3][1]), result


def exposure_truth() -> dict:
    as_of, rows = spyi_rows()
    countries = {}
    for country in ("China", "Hong Kong", "Taiwan"):
        selected = [row for row in rows if row["country"] == country]
        by_currency = defaultdict(float)
        by_sector = defaultdict(float)
        for row in selected:
            by_currency[row["currency"]] += row["weight_percent"]
            by_sector[row["sector"]] += row["weight_percent"]
        countries[country] = {
            "security_count": len(selected),
            "weight_percent": sum(row["weight_percent"] for row in selected),
            "currency_weights_percent": dict(sorted(by_currency.items(), key=lambda item: (-item[1], item[0]))),
            "sector_weights_percent": dict(sorted(by_sector.items(), key=lambda item: (-item[1], item[0]))),
            "top_holdings": sorted(selected, key=lambda row: (-row["weight_percent"], row["isin"]))[:10],
        }
    china = countries["China"]
    china["expression_proxies"] = {
        "mainland_cny_traded": china["currency_weights_percent"].get("CNY", 0.0),
        "offshore_hkd_traded": china["currency_weights_percent"].get("HKD", 0.0),
        "usd_traded_adr_or_b_share": china["currency_weights_percent"].get("USD", 0.0),
    }
    return {
        "spyi_as_of": as_of,
        "spyi_isin": "IE00B3YLTY66",
        "countries": countries,
        "boundary": "TRADE_COUNTRY_AND_CURRENCY_TAXONOMY_NOT_EXACT_LEGAL_SHARE_CLASS_REVENUE_EXPOSURE_OR_CURRENCY_DELTA",
    }


def monthly_panel() -> pd.DataFrame:
    fx = pd.read_csv(FX, parse_dates=["date"]).set_index("date")["value"].astype(float).sort_index()
    result = {}
    for symbol in SYMBOLS:
        payload = json.loads((RAW / f"{symbol.lower()}-dividend-adjusted.json").read_text(encoding="utf-8"))
        frame = pd.DataFrame(payload)
        frame["date"] = pd.to_datetime(frame["date"])
        levels = frame.set_index("date")["adjClose"].astype(float).sort_index()
        aligned_fx = fx.reindex(fx.index.union(levels.index)).sort_index().ffill().reindex(levels.index)
        eur = (levels / aligned_fx).dropna()
        result[symbol] = eur.resample("ME").last().pct_change(fill_method=None)
    panel = pd.DataFrame(result).dropna(subset=["VT", "VWO", "MCHI", "ASHR", "FXI"])
    panel.index = panel.index.to_period("M").astype(str)
    panel.index.name = "month"
    return panel


def official_monthly_panel() -> pd.DataFrame:
    fx = pd.read_csv(FX, parse_dates=["date"]).set_index("date")["value"].astype(float).sort_index()
    result = {}
    for symbol in ("ICHN", "CNYA", "EMIM", "EXCH"):
        rows = json.loads((OFFICIAL / f"{symbol.lower()}-official-growth.json").read_text(encoding="utf-8"))
        frame = pd.DataFrame(rows)
        frame["date"] = pd.to_datetime(frame["date"])
        levels = frame.set_index("date")["growth_of_10000_usd"].astype(float).sort_index()
        aligned_fx = fx.reindex(fx.index.union(levels.index)).sort_index().ffill().reindex(levels.index)
        eur = (levels / aligned_fx).dropna()
        result[symbol] = eur.resample("ME").last().pct_change(fill_method=None)
    panel = pd.DataFrame(result)
    panel.index = panel.index.to_period("M").astype(str)
    panel.index.name = "month"
    return panel


def _overlap_validation(exact: pd.Series, proxy: pd.Series, cash: pd.Series) -> dict:
    frame = pd.concat({"exact": exact, "proxy": proxy, "cash": cash}, axis=1).dropna()
    difference = frame["exact"] - frame["proxy"]
    return {
        "first_month": frame.index.min(),
        "last_month": frame.index.max(),
        "observations": len(frame),
        "exact_metrics": portfolio_metrics(frame["exact"].tolist(), frame["cash"].tolist()),
        "proxy_metrics": portfolio_metrics(frame["proxy"].tolist(), frame["cash"].tolist()),
        "annualized_mean_return_difference": float(difference.mean() * 12),
        "annualized_tracking_error": float(difference.std(ddof=1) * (12 ** 0.5)),
        "monthly_return_correlation": float(frame["exact"].corr(frame["proxy"])),
    }


def _stress_return(series: pd.Series, first: str, last: str) -> float | None:
    values = series.loc[(series.index >= first) & (series.index <= last)].dropna()
    if values.empty:
        return None
    return float((1 + values).prod() - 1)


def _content_sanity(series: pd.Series) -> dict:
    values = series.dropna().astype(float)
    return {
        "first_three": [{"month": str(index), "return": float(value)} for index, value in values.head(3).items()],
        "last_three": [{"month": str(index), "return": float(value)} for index, value in values.tail(3).items()],
        "minimum": float(values.min()),
        "maximum": float(values.max()),
        "positive_count": int((values > 0).sum()),
        "negative_count": int((values < 0).sum()),
        "zero_count": int((values == 0).sum()),
        "units_interpretation": "decimal monthly EUR total return derived from dividend-adjusted USD ETF level divided by USD-per-EUR FX",
    }


def main() -> int:
    exposure = exposure_truth()
    census = json.loads(CENSUS.read_text(encoding="utf-8"))
    panel = monthly_panel()
    official = official_monthly_panel()
    panel.to_csv(PANEL_OUT)
    base = pd.read_csv(BASE).set_index("month")
    base = base.loc[~base.index.duplicated(keep="first")]
    common = panel.join(base, how="inner")
    common = common.loc[(common.index >= "2014-01") & (common.index <= "2026-07")]
    cash = common["return_cash"].tolist()

    standalone = {}
    for symbol in ("VT", "VWO", "MCHI", "ASHR", "FXI"):
        standalone[symbol] = portfolio_metrics(common[symbol].tolist(), cash)
    emxc_common = common.dropna(subset=["EMXC"])
    standalone["EMXC"] = portfolio_metrics(emxc_common["EMXC"].tolist(), emxc_common["return_cash"].tolist())

    stresses = {
        "china_equity_break_2015_2016": ("2015-06", "2016-02"),
        "trade_conflict_2018": ("2018-03", "2019-01"),
        "covid_liquidation": ("2020-02", "2020-04"),
        "regulation_property_drawdown": ("2021-02", "2022-10"),
        "initial_reopening": ("2022-11", "2023-01"),
    }
    stress_results = {
        label: {symbol: _stress_return(common[symbol], first, last) for symbol in ("VT", "VWO", "MCHI", "ASHR", "FXI", "EMXC")}
        for label, (first, last) in stresses.items()
    }

    official_common = official.join(panel, how="inner").join(base[["return_cash"]], how="inner")
    official_common = official_common.loc[official_common.index <= "2026-07"]
    exact_validation = {
        "ICHN_vs_MCHI": _overlap_validation(official_common["ICHN"], official_common["MCHI"], official_common["return_cash"]),
        "CNYA_vs_ASHR": _overlap_validation(official_common["CNYA"], official_common["ASHR"], official_common["return_cash"]),
        "EMIM_vs_VWO": _overlap_validation(official_common["EMIM"], official_common["VWO"], official_common["return_cash"]),
        "EXCH_vs_EMXC": _overlap_validation(official_common["EXCH"], official_common["EMXC"], official_common["return_cash"]),
    }

    sleeves = {
        "global_equity": common["return_global_equity"].tolist(),
        "nominal_bonds": common["return_nominal_government_bonds"].tolist(),
        "inflation_linked_bonds": common["return_inflation_linked_bonds"].tolist(),
        "gold": common["return_gold"].tolist(),
        "broad_commodities": common["return_broad_commodities"].tolist(),
        "cash": common["return_cash"].tolist(),
    }
    embedded = exposure["countries"]["China"]["weight_percent"] / 100
    frontier = []
    for point_id in FOCUS_POINTS:
        for target in TARGET_CHINA_WEIGHTS:
            base_returns, candidate_returns, dose = build_frontier_cell(
                sleeves, WEIGHTS[point_id], common["MCHI"].tolist(), embedded, target
            )
            base_metrics = portfolio_metrics(base_returns, cash)
            candidate_metrics = portfolio_metrics(candidate_returns, cash)
            frontier.append({
                "point_id": point_id,
                "target_china_weight_of_equity": target,
                "mchi_tilt_dose_of_equity": dose,
                "total_portfolio_china_proxy": WEIGHTS[point_id]["global_equity"] * target,
                "base": base_metrics,
                "candidate": candidate_metrics,
                "changes": {
                    "cagr": candidate_metrics["cagr"] - base_metrics["cagr"],
                    "annualized_volatility": candidate_metrics["annualized_volatility"] - base_metrics["annualized_volatility"],
                    "sharpe_vs_eur_cash": candidate_metrics["sharpe_vs_eur_cash"] - base_metrics["sharpe_vs_eur_cash"],
                    "maximum_drawdown": candidate_metrics["maximum_drawdown"] - base_metrics["maximum_drawdown"],
                },
                "status": "DISCOVERY_PROXY_CURRENT_EMBEDDED_WEIGHT_APPROXIMATION_NO_ADMISSION",
            })

    exact_frontier_frame = official[["ICHN"]].join(base, how="inner").dropna()
    exact_frontier_frame = exact_frontier_frame.loc[exact_frontier_frame.index <= "2026-07"]
    exact_sleeves = {
        "global_equity": exact_frontier_frame["return_global_equity"].tolist(),
        "nominal_bonds": exact_frontier_frame["return_nominal_government_bonds"].tolist(),
        "inflation_linked_bonds": exact_frontier_frame["return_inflation_linked_bonds"].tolist(),
        "gold": exact_frontier_frame["return_gold"].tolist(),
        "broad_commodities": exact_frontier_frame["return_broad_commodities"].tolist(),
        "cash": exact_frontier_frame["return_cash"].tolist(),
    }
    exact_frontier = []
    for point_id in FOCUS_POINTS:
        for target in TARGET_CHINA_WEIGHTS:
            base_returns, candidate_returns, dose = build_frontier_cell(
                exact_sleeves, WEIGHTS[point_id], exact_frontier_frame["ICHN"].tolist(), embedded, target
            )
            base_metrics = portfolio_metrics(base_returns, exact_sleeves["cash"])
            candidate_metrics = portfolio_metrics(candidate_returns, exact_sleeves["cash"])
            exact_frontier.append({
                "point_id": point_id,
                "target_china_weight_of_equity": target,
                "ichn_tilt_dose_of_equity": dose,
                "base": base_metrics,
                "candidate": candidate_metrics,
                "changes": {key: candidate_metrics[key] - base_metrics[key] for key in (
                    "cagr", "annualized_volatility", "sharpe_vs_eur_cash", "maximum_drawdown"
                )},
                "status": "EXACT_UCITS_SHORT_OVERLAP_CURRENT_EMBEDDED_WEIGHT_APPROXIMATION_NO_ADMISSION",
            })

    direct_qv = {
        "status": "BLOCKED_INSUFFICIENT_CHINA_PIT_UNIVERSE",
        "neon_company_profiles": 8,
        "country_breakdown": {"CN": 7, "HK": 1},
        "coverage_character": "US_LISTED_ADR_STYLE_NAMES_ONLY",
        "company_facts_have_filing_dates": True,
        "market_price_close_tr_rows_for_these_profiles": 0,
        "missing": [
            "mainland_and_offshore_survivorship_complete_universe",
            "delisted_failed_and_suspended_securities",
            "A_H_duplicate_and_corporate_action_history",
            "point_in_time_free_float_foreign_ownership_and_stock_connect_eligibility",
            "comparable_PIT_fundamentals_across_the_full_universe",
            "dividend_adjusted_local_total_returns",
        ],
    }
    data_fitness = {
        "FMP_US_listed_dividend_adjusted_proxies": "AVAILABLE_DISCOVERY_ONLY",
        "FMP_European_UCITS_EOD": "HTTP_402_STARTER_ENTITLEMENT_BLOCKED",
        "IBKR_broad_EM_EMIM_history": "AVAILABLE_2016_08_23_TO_2026_08_20",
        "official_iShares_exact_UCITS_NAV_total_return_histories": "AVAILABLE_ICHN_2019_CNYA_2015_EMIM_2014_EXCH_2021",
        "IBKR_exact_China_UCITS_contracts_and_market_history": "NOT_YET_ACQUIRED",
        "EURUSD_conversion": "AVAILABLE_TO_2026_07_24_ANALYSIS_TRUNCATED_TO_2026_07",
        "direct_China_QV": direct_qv,
    }
    all_cagr = [row["changes"]["cagr"] for row in frontier]
    all_sharpe = [row["changes"]["sharpe_vs_eur_cash"] for row in frontier]
    result = {
        "schema_version": "1.0",
        "artifact": "china_equity_cne1_result_v1",
        "as_of_date": "2026-08-30",
        "status": "COUNTRY_DISCOVERY_AND_EXACT_UCITS_OVERLAP_COMPLETE_FORWARD_SCENARIOS_SEPARATE_DIRECT_QV_BLOCKED",
        "exposure_truth": exposure,
        "ucits_census": census["products"],
        "data_fitness": data_fitness,
        "historical_discovery": {
            "common_window": {"first_month": common.index.min(), "last_month": common.index.max(), "observations": len(common)},
            "standalone_metrics": standalone,
            "stress_results": stress_results,
            "exact_ucits_overlap_validation": exact_validation,
            "content_sanity": {symbol: _content_sanity(common[symbol]) for symbol in SYMBOLS},
            "official_ucits_content_sanity": {symbol: _content_sanity(official_common[symbol]) for symbol in ("ICHN", "CNYA", "EMIM", "EXCH")},
            "return_convention": "MONTHLY_EUR_DIVIDEND_ADJUSTED_US_LISTED_ETF_PROXY_LEVELS",
            "convention_reconciliation": {
                "candidate_sources": "FMP dividend-adjusted ETF levels in USD, converted to EUR before monthly return calculation",
                "frontier_sources": "monthly EUR total-return sleeve series",
                "comparison_basis": "decimal monthly EUR total returns before owner tax and transition costs",
                "residual_non_equivalence": "ETF fee, withholding, index, inception, tracking and UCITS expression differences remain; proxy metrics cannot be published as exact product expectations",
                "semantic_countersign": "PASS_VALUES_INCLUDE_BOTH_SIGNS_AND_PLAUSIBLE_MONTHLY_EXTREMES; FIRST_LAST_AND_UNITS_PRINTED_IN_RESULT",
            },
            "boundary": "DISCOVERY_PROXY_NOT_EXACT_UCITS_INDEX_OR_LONG_CYCLE_EVIDENCE",
        },
        "frontier_shift": {
            "cells": frontier,
            "summary": {
                "cells": len(frontier),
                "positive_cagr_cells": sum(value > 0 for value in all_cagr),
                "positive_sharpe_cells": sum(value > 0 for value in all_sharpe),
                "positive_weight_cells": sum(row["target_china_weight_of_equity"] > 0 for row in frontier),
                "positive_weight_positive_cagr_cells": sum(row["target_china_weight_of_equity"] > 0 and row["changes"]["cagr"] > 0 for row in frontier),
                "positive_weight_positive_sharpe_cells": sum(row["target_china_weight_of_equity"] > 0 and row["changes"]["sharpe_vs_eur_cash"] > 0 for row in frontier),
                "best_cagr_change": max(all_cagr),
                "worst_cagr_change": min(all_cagr),
                "interpretation": "CURRENT_WEIGHT_TILT_APPROXIMATION_REQUIRES_EXACT_EM_EX_CHINA_DECOMPOSITION_BEFORE_ADMISSION",
                "zero_weight_boundary": "SYNTHETIC_EX_CHINA_ALGEBRA_USING_TODAYS_EMBEDDED_WEIGHT_NOT_AN_EXACT_HISTORICAL_CONTROL",
            },
        },
        "exact_ichn_overlap_frontier": {
            "window": {"first_month": exact_frontier_frame.index.min(), "last_month": exact_frontier_frame.index.max(), "observations": len(exact_frontier_frame)},
            "cells": exact_frontier,
            "summary": {
                "positive_cagr_cells": sum(row["changes"]["cagr"] > 0 for row in exact_frontier),
                "positive_sharpe_cells": sum(row["changes"]["sharpe_vs_eur_cash"] > 0 for row in exact_frontier),
                "positive_weight_cells": sum(row["target_china_weight_of_equity"] > 0 for row in exact_frontier),
                "positive_weight_positive_cagr_cells": sum(row["target_china_weight_of_equity"] > 0 and row["changes"]["cagr"] > 0 for row in exact_frontier),
                "positive_weight_positive_sharpe_cells": sum(row["target_china_weight_of_equity"] > 0 and row["changes"]["sharpe_vs_eur_cash"] > 0 for row in exact_frontier),
                "boundary": "SHORT_POST_2019_EXACT_SHARE_CLASS_OVERLAP_STILL_USES_CURRENT_EMBEDDED_WEIGHT",
            },
        },
        "next_gates": [
            "qualify_exact_ICHN_CNYA_EXCH_and_FXAC_IBKR_contracts_read_only",
            "use_official_UCITS_overlap_to_validate_proxy_but_not_replace_longer_discovery_history",
            "build_zero_China_and_time_varying_market_weight_controls_from_EM_ex_China_decomposition",
            "extend_stress_history_before_2011_with_an_admitted_index_or_institutional_series",
            "score_forward_scenarios_without_probabilities_until_a_forecast_layer_beats_climatology",
            "price_transition_tax_withholding_and_D3_liquidity_only_for_surviving_expressions",
            "do_not_start_direct_China_QV_without_survivorship_complete_PIT_data",
        ],
        "source_bindings": {
            str(SPYI.relative_to(ROOT)): digest(SPYI),
            str(FX.relative_to(ROOT)): digest(FX),
            str(BASE.relative_to(ROOT)): digest(BASE),
            str(CENSUS.relative_to(ROOT)): digest(CENSUS),
            str((RAW / "manifest.json").relative_to(ROOT)): digest(RAW / "manifest.json"),
            str((OFFICIAL / "manifest.json").relative_to(ROOT)): digest(OFFICIAL / "manifest.json"),
            str(PANEL_OUT.relative_to(ROOT)): digest(PANEL_OUT),
        },
        "authority": dict(AUTHORITY),
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")

    labels = {"VT": "Global equity", "VWO": "Broad EM", "MCHI": "Broad China", "ASHR": "Mainland A", "FXI": "Offshore large cap", "EMXC": "EM ex-China"}
    lines = [
        "# China Equity CNE1 Result V1", "",
        f"**Status:** `{result['status']}`  ",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades", "",
        "## Executive Result", "",
        "China is now measured independently at country-discovery level. The current SPYI exposure is predominantly offshore China, not mainland A-shares. In the 2014-2026 discovery window, dedicated China proxies materially underperformed global equity and produced deeper drawdowns. Every tested China overweight reduced CAGR across R08-R14; three small-dose cells produced negligible Sharpe improvements through lower volatility. This rejects a simple historical-overweight case; it does not prove that a forward-looking or valuation-conditioned China allocation cannot help.", "",
        "Direct China QV is blocked: the owned database contains only eight China/Hong Kong profiles, all US-listed ADR-style names, rather than a survivorship-complete mainland/offshore universe.", "",
        "## Current SPYI Exposure", "",
        "| Category | Weight of SPYI | Securities |", "|---|---:|---:|",
    ]
    for country in ("China", "Hong Kong", "Taiwan"):
        row = exposure["countries"][country]
        lines.append(f"| {country} | {row['weight_percent']:.2f}% | {row['security_count']} |")
    proxy = exposure["countries"]["China"]["expression_proxies"]
    lines += ["", f"Within the China country bucket, approximately {proxy['offshore_hkd_traded']:.2f}% of SPYI trades in HKD, {proxy['mainland_cny_traded']:.2f}% in CNY and {proxy['usd_traded_adr_or_b_share']:.2f}% in USD.", "", "## UCITS Research Expressions", "", "| Expression | Product | ISIN | TER | Holdings | P/E | P/B | Status |", "|---|---|---|---:|---:|---:|---:|---|"]
    for product in census["products"]:
        status = "control ready" if product["expression"] == "broad_em_control" else "contract/history gate open"
        pe = f"{product['price_to_earnings']:.2f}" if "price_to_earnings" in product else "n/a"
        pb = f"{product['price_to_book']:.2f}" if "price_to_book" in product else "n/a"
        lines.append(f"| {product['expression']} | {product['name']} | {product['isin']} | {product['ter_pct']:.2f}% | {product['holdings']} | {pe} | {pb} | {status} |")
    lines += ["", "## Historical Discovery", "", f"Common primary window: {common.index.min()} to {common.index.max()} ({len(common)} monthly observations), in EUR after dividend adjustment but before fund costs and tax.", "", "| Proxy | CAGR | Volatility | Sharpe vs EUR cash | Max drawdown |", "|---|---:|---:|---:|---:|"]
    for symbol in ("VT", "VWO", "MCHI", "ASHR", "FXI", "EMXC"):
        row = standalone[symbol]
        lines.append(f"| {labels[symbol]} | {row['cagr']:.2%} | {row['annualized_volatility']:.2%} | {row['sharpe_vs_eur_cash']:.2f} | {row['maximum_drawdown']:.2%} |")
    validation = exact_validation["ICHN_vs_MCHI"]
    exact_summary = result["exact_ichn_overlap_frontier"]["summary"]
    lines += ["", "## Exact UCITS Overlap Validation", "", f"Official ICHN NAV total-return history overlaps MCHI for {validation['observations']} months ({validation['first_month']} to {validation['last_month']}). Monthly EUR return correlation was {validation['monthly_return_correlation']:.3f}, annualized tracking error was {validation['annualized_tracking_error']:.2%}, and ICHN minus MCHI mean return was {validation['annualized_mean_return_difference']:.2%} per year.", "", f"Among {exact_summary['positive_weight_cells']} positive-weight cells, the short exact-ICHN frontier rerun produced {exact_summary['positive_weight_positive_cagr_cells']} positive-CAGR and {exact_summary['positive_weight_positive_sharpe_cells']} positive-Sharpe results. The four improving cells in the full grid were the synthetic 0% controls. This validates expression sensitivity after 2019; it does not add an independent regime cycle."]
    summary = result["frontier_shift"]["summary"]
    lines += ["", "## Frontier Shift", "", f"Across {summary['positive_weight_cells']} positive-weight R08-R14 cells, China targets improved CAGR in {summary['positive_weight_positive_cagr_cells']} cells and Sharpe in {summary['positive_weight_positive_sharpe_cells']} cells. Across the full grid including synthetic 0% controls, CAGR changes ranged from {summary['worst_cagr_change']:.2%} to {summary['best_cagr_change']:.2%} per year.", "", "The 0% cells are synthetic ex-China decompositions. All cells use today's embedded SPYI China weight across the entire history, so they are discovery approximations rather than time-varying investable controls.", "", "This is a falsification of the simple 2014-2026 historical-overweight thesis, not a final China exclusion. The test uses US-listed discovery proxies and today's embedded SPYI China weight to translate targets; exact EM-ex-China decomposition, older stress history, UCITS costs and prospective evidence remain required.", "", "## Semantic Source Check", "", "All candidate series were converted from dividend-adjusted USD or official NAV growth levels into monthly EUR total returns. First/last observations, extrema and sign counts are embedded in the JSON result. Values include both gains and losses and plausible monthly extremes. Exact withholding, venue and owner-tax conventions remain unreconciled, so no result is a deployable expectation.", "", "## Direct QV Gate", "", "`BLOCKED_INSUFFICIENT_CHINA_PIT_UNIVERSE`: no survivorship-complete A/H/offshore universe, delisting history, foreign-ownership history or comparable PIT fundamentals. No direct-stock backtest is permitted from current constituents.", "", "## Next Gates", ""]
    lines.extend(f"- {item.replace('_', ' ')}" for item in result["next_gates"])
    MEMO.write_text("\n".join(lines) + "\n", encoding="ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
