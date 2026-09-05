#!/usr/bin/env python3
"""Run CNE1 long-history controls and R10-R14 frontier research."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.china_equity_long_history_v1 import (
    AUTHORITY,
    block_bootstrap_annualized_mean_difference,
    fixed_china_equity_returns,
    performance_metrics,
    portfolio_returns,
)
from scripts.run_china_equity_research_v1 import WEIGHTS


PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
MSCI = PRIVATE / "china-equity-v1/msci-public-history/msci-cne1-monthly-eur-net.csv"
MSCI_MANIFEST = MSCI.parent / "manifest.json"
BASE = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
OUT = ROOT / "docs/fund/china-equity-cne1-long-history-result-v1-2026-08-30.json"
MEMO = ROOT / "docs/fund/china-equity-cne1-long-history-result-v1-2026-08-30.md"

COL = {
    "china": "CHINA Standard (Large+Mid Cap)",
    "em": "EM (EMERGING MARKETS) Standard (Large+Mid Cap)",
    "em_ex_china": "EM (EMERGING MARKETS) ex CHINA Standard (Large+Mid Cap)",
    "acwi": "ACWI IMI IMI (Large+Mid+Small Cap)",
    "acwi_ex_china": "ACWI ex CHINA IMI IMI (Large+Mid+Small Cap)",
    "china_a": "CHINA A Standard (Large+Mid Cap)",
    "china_h": "CHINA H Standard (Large+Mid Cap)",
    "china_p_chip": "CHINA P CHIP Standard (Large+Mid Cap)",
    "china_red_chip": "CHINA RED CHIP Standard (Large+Mid Cap)",
    "china_value": "CHINA VALUE Standard (Large+Mid Cap)",
    "china_quality": "CHINA QUALITY Standard (Large+Mid Cap)",
}
TARGETS = (0.0, 0.025, 0.05, 0.10, 0.15, 0.20)
STRESSES = {
    "dotcom_and_wto_entry": ("2001-01", "2003-03"),
    "global_financial_crisis": ("2007-10", "2009-03"),
    "china_stimulus_rebound": ("2008-11", "2010-12"),
    "china_equity_break": ("2015-06", "2016-02"),
    "trade_conflict": ("2018-03", "2019-01"),
    "covid_liquidation": ("2020-02", "2020-04"),
    "regulation_and_property": ("2021-02", "2022-10"),
    "initial_reopening": ("2022-11", "2023-01"),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_returns() -> tuple[pd.DataFrame, dict]:
    levels = pd.read_csv(MSCI, thousands=",")
    levels["Date"] = pd.to_datetime(levels["Date"], format="%b %d, %Y")
    levels = levels.set_index("Date").sort_index()
    levels = levels.rename(columns={value: key for key, value in COL.items()})
    levels = levels[list(COL)]
    returns = levels.pct_change(fill_method=None)
    returns.index = returns.index.to_period("M").astype(str)
    sanity = {}
    for name in levels:
        valid_levels = levels[name].dropna()
        valid_returns = returns[name].dropna()
        sanity[name] = {
            "first_level_observations": [{"date": index.strftime("%Y-%m-%d"), "level": float(value)} for index, value in valid_levels.head(3).items()],
            "last_level_observations": [{"date": index.strftime("%Y-%m-%d"), "level": float(value)} for index, value in valid_levels.tail(3).items()],
            "level_minimum": float(valid_levels.min()),
            "level_maximum": float(valid_levels.max()),
            "return_minimum": float(valid_returns.min()),
            "return_maximum": float(valid_returns.max()),
            "positive_return_count": int((valid_returns > 0).sum()),
            "negative_return_count": int((valid_returns < 0).sum()),
            "zero_return_count": int((valid_returns == 0).sum()),
            "units_interpretation": "monthly EUR net total-return index level; return is adjacent-level percentage change",
        }
    return returns, sanity


def compound(series: pd.Series, first: str, last: str) -> dict:
    values = series.loc[(series.index >= first) & (series.index <= last)].dropna()
    expected = len(pd.period_range(first, last, freq="M"))
    complete = len(values) == expected
    return {
        "cumulative_return": float((1 + values).prod() - 1) if complete else None,
        "observed_months": len(values),
        "expected_months": expected,
        "complete_window": complete,
    }


def main() -> int:
    returns, sanity = load_returns()
    factor_frame = returns[["china", "china_value", "china_quality"]].dropna()
    factor_frame["china_qv_equal"] = 0.5 * factor_frame["china_value"] + 0.5 * factor_frame["china_quality"]
    standalone = {}
    for name in COL:
        values = returns[name].dropna()
        standalone[name] = {
            "first_month": values.index.min(),
            "last_month": values.index.max(),
            "metrics": performance_metrics(values.tolist()),
        }
    factor_diagnostic = {}
    for name in ("china", "china_value", "china_quality", "china_qv_equal"):
        values = factor_frame[name]
        factor_diagnostic[name] = performance_metrics(values.tolist())
    broad_factor = factor_diagnostic["china"]
    for name in ("china_value", "china_quality", "china_qv_equal"):
        factor_diagnostic[name]["changes_vs_broad_china"] = {
            "cagr": factor_diagnostic[name]["cagr"] - broad_factor["cagr"],
            "annualized_volatility": factor_diagnostic[name]["annualized_volatility"] - broad_factor["annualized_volatility"],
            "return_to_risk": factor_diagnostic[name]["return_to_risk"] - broad_factor["return_to_risk"],
            "maximum_drawdown": factor_diagnostic[name]["maximum_drawdown"] - broad_factor["maximum_drawdown"],
        }

    stress = {
        label: {name: compound(returns[name], first, last) for name in COL}
        for label, (first, last) in STRESSES.items()
    }

    base = pd.read_csv(BASE).drop_duplicates("month").set_index("month")
    needed = [
        "return_nominal_government_bonds", "return_inflation_linked_bonds",
        "return_gold", "return_broad_commodities", "return_cash",
        "inflation_first_release_monthly",
    ]
    aligned = returns[["china", "china_value", "china_quality", "acwi", "acwi_ex_china"]].join(base[needed], how="inner").dropna()
    aligned["china_qv_equal"] = 0.5 * aligned["china_value"] + 0.5 * aligned["china_quality"]
    other = {
        "nominal_bonds": aligned["return_nominal_government_bonds"].tolist(),
        "inflation_linked_bonds": aligned["return_inflation_linked_bonds"].tolist(),
        "gold": aligned["return_gold"].tolist(),
        "broad_commodities": aligned["return_broad_commodities"].tolist(),
        "cash": aligned["return_cash"].tolist(),
    }
    cash = aligned["return_cash"].tolist()
    inflation = aligned["inflation_first_release_monthly"].tolist()
    frontier = []
    factor_frontier = []
    for point_id in ("R10", "R12", "R14"):
        market_returns = portfolio_returns(aligned["acwi"].tolist(), other, WEIGHTS[point_id])
        market_metrics = performance_metrics(market_returns, cash, inflation)
        for target in TARGETS:
            equity = fixed_china_equity_returns(
                aligned["china"].tolist(), aligned["acwi_ex_china"].tolist(), target
            )
            candidate_returns = portfolio_returns(equity, other, WEIGHTS[point_id])
            candidate = performance_metrics(candidate_returns, cash, inflation)
            frontier.append({
                "point_id": point_id,
                "target_china_weight_of_equity": target,
                "total_portfolio_china_weight": WEIGHTS[point_id]["global_equity"] * target,
                "market_weight_control": market_metrics,
                "fixed_weight_candidate": candidate,
                "changes_vs_observed_market_weight_control": {
                    "cagr": candidate["cagr"] - market_metrics["cagr"],
                    "annualized_volatility": candidate["annualized_volatility"] - market_metrics["annualized_volatility"],
                    "return_to_risk": candidate["return_to_risk"] - market_metrics["return_to_risk"],
                    "maximum_drawdown": candidate["maximum_drawdown"] - market_metrics["maximum_drawdown"],
                    "monthly_expected_shortfall_95": candidate["monthly_expected_shortfall_95"] - market_metrics["monthly_expected_shortfall_95"],
                },
                "paired_return_difference_uncertainty": block_bootstrap_annualized_mean_difference(
                    candidate_returns, market_returns,
                    seed=10_000 + int(point_id[1:]) * 100 + int(target * 1000),
                ),
            })
            if target > 0:
                qv_equity = fixed_china_equity_returns(
                    aligned["china_qv_equal"].tolist(), aligned["acwi_ex_china"].tolist(), target
                )
                qv_returns = portfolio_returns(qv_equity, other, WEIGHTS[point_id])
                qv_metrics = performance_metrics(qv_returns, cash, inflation)
                factor_frontier.append({
                    "point_id": point_id,
                    "target_china_weight_of_equity": target,
                    "total_portfolio_china_weight": WEIGHTS[point_id]["global_equity"] * target,
                    "market_weight_control": market_metrics,
                    "broad_china_fixed_weight": candidate,
                    "china_qv_equal_fixed_weight": qv_metrics,
                    "qv_changes_vs_market_weight_control": {
                        "cagr": qv_metrics["cagr"] - market_metrics["cagr"],
                        "annualized_volatility": qv_metrics["annualized_volatility"] - market_metrics["annualized_volatility"],
                        "return_to_risk": qv_metrics["return_to_risk"] - market_metrics["return_to_risk"],
                        "maximum_drawdown": qv_metrics["maximum_drawdown"] - market_metrics["maximum_drawdown"],
                    },
                    "qv_changes_vs_same_weight_broad_china": {
                        "cagr": qv_metrics["cagr"] - candidate["cagr"],
                        "annualized_volatility": qv_metrics["annualized_volatility"] - candidate["annualized_volatility"],
                        "return_to_risk": qv_metrics["return_to_risk"] - candidate["return_to_risk"],
                        "maximum_drawdown": qv_metrics["maximum_drawdown"] - candidate["maximum_drawdown"],
                    },
                    "paired_return_difference_uncertainty_vs_market": block_bootstrap_annualized_mean_difference(
                        qv_returns, market_returns,
                        seed=20_000 + int(point_id[1:]) * 100 + int(target * 1000),
                    ),
                    "status": "INDEX_LEVEL_DISCOVERY_NO_EXACT_OWNER_ELIGIBLE_IMPLEMENTATION",
                })

    improvements = [cell for cell in frontier if cell["changes_vs_observed_market_weight_control"]["return_to_risk"] > 0]
    positive = [cell for cell in frontier if cell["target_china_weight_of_equity"] > 0]
    positive_cagr = [cell for cell in positive if cell["changes_vs_observed_market_weight_control"]["cagr"] > 0]
    large_dose = [cell for cell in frontier if cell["target_china_weight_of_equity"] >= 0.10]
    qv_confident = [cell for cell in factor_frontier if cell["paired_return_difference_uncertainty_vs_market"]["p05"] > 0]
    result = {
        "artifact": "china_equity_cne1_long_history_result_v1",
        "as_of": "2026-08-30",
        "authority": AUTHORITY,
        "source": {
            "normalized_private_sha256": digest(MSCI),
            "manifest_sha256": digest(MSCI_MANIFEST),
            "convention": "monthly EUR MSCI net total return",
            "raw_redistribution": "prohibited; derived research statistics only are public",
            "history_boundary": "MSCI China returns begin 2001-01; pre-launch portions may be backtested by provider; not PIT alpha evidence",
        },
        "content_sanity": sanity,
        "standalone": standalone,
        "factor_diagnostic_common_window": {
            "first_month": factor_frame.index.min(),
            "last_month": factor_frame.index.max(),
            "observations": len(factor_frame),
            "metrics": factor_diagnostic,
            "boundary": "index-level discovery only; no exact UCITS implementation, stock-level PIT claim, or frontier admission",
        },
        "stress_windows": {label: {"first_month": first, "last_month": last} for label, (first, last) in STRESSES.items()},
        "stress_returns": stress,
        "frontier_window": {
            "first_month": aligned.index.min(),
            "last_month": aligned.index.max(),
            "observations": len(aligned),
            "approximate_independent_10y_windows": len(aligned) // 120,
            "control": "observed MSCI ACWI IMI; fixed doses use MSCI China plus MSCI ACWI ex China IMI",
        },
        "frontier": frontier,
        "factor_frontier": factor_frontier,
        "summary": {
            "frontier_cells": len(frontier),
            "positive_china_cells": len(positive),
            "positive_china_cells_improving_cagr": len(positive_cagr),
            "all_cells_improving_return_to_risk": len(improvements),
            "positive_china_cells_improving_return_to_risk": len([cell for cell in improvements if cell["target_china_weight_of_equity"] > 0]),
            "fixed_10_to_20_percent_cells_improving_cagr": len([cell for cell in large_dose if cell["changes_vs_observed_market_weight_control"]["cagr"] > 0]),
            "fixed_10_to_20_percent_cells_improving_return_to_risk": len([cell for cell in large_dose if cell["changes_vs_observed_market_weight_control"]["return_to_risk"] > 0]),
            "china_qv_index_blend_improves_return_to_risk_vs_broad_china": factor_diagnostic["china_qv_equal"]["changes_vs_broad_china"]["return_to_risk"] > 0,
            "china_qv_frontier_cells": len(factor_frontier),
            "china_qv_frontier_cells_improving_cagr_vs_market_control": len([cell for cell in factor_frontier if cell["qv_changes_vs_market_weight_control"]["cagr"] > 0]),
            "china_qv_frontier_cells_improving_return_to_risk_vs_market_control": len([cell for cell in factor_frontier if cell["qv_changes_vs_market_weight_control"]["return_to_risk"] > 0]),
            "china_qv_frontier_cells_with_positive_5th_percentile_paired_return_difference": len(qv_confident),
            "disposition": "0%-5% fixed weights are near the observed market-weight control; 10%-20% fixed weights fail; adaptive valuation-conditioned rule remains untested",
        },
        "limitations": [
            "The 25.5-year China history contains only about two independent ten-year windows.",
            "Index history cannot prove exact UCITS costs, tax, spreads or owner implementation.",
            "Pre-launch MSCI history may be provider-backtested and is not point-in-time forecasting evidence.",
            "EUR index returns include currency effects but do not separately attribute CNY, HKD and USD components.",
            "Fixed target weights are research counterfactuals, not historical investable products or recommendations.",
        ],
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")

    china = standalone["china"]["metrics"]
    acwi = standalone["acwi"]["metrics"]
    ex_china = standalone["acwi_ex_china"]["metrics"]
    lines = [
        "# China Equity CNE1 Long-History Result V1", "", "**Date:** 2026-08-30  ",
        "**Authority:** research only; no selection, allocation, deployment, orders or trades", "",
        "## Result", "",
        "The observed-control rerun removes the earlier backward projection of today's SPYI China weight. "
        "It compares the actual MSCI ACWI IMI market-weight path with fixed China doses constructed from "
        "MSCI China and MSCI ACWI ex China IMI, all in EUR net-total-return convention.", "",
        "| Series | Window | CAGR | Volatility | Return/risk | Max drawdown |", "|---|---:|---:|---:|---:|---:|",
        f"| MSCI China | {standalone['china']['first_month']} to {standalone['china']['last_month']} | {china['cagr']:.2%} | {china['annualized_volatility']:.2%} | {china['return_to_risk']:.2f} | {china['maximum_drawdown']:.2%} |",
        f"| MSCI ACWI IMI | {standalone['acwi']['first_month']} to {standalone['acwi']['last_month']} | {acwi['cagr']:.2%} | {acwi['annualized_volatility']:.2%} | {acwi['return_to_risk']:.2f} | {acwi['maximum_drawdown']:.2%} |",
        f"| MSCI ACWI ex China IMI | {standalone['acwi_ex_china']['first_month']} to {standalone['acwi_ex_china']['last_month']} | {ex_china['cagr']:.2%} | {ex_china['annualized_volatility']:.2%} | {ex_china['return_to_risk']:.2f} | {ex_china['maximum_drawdown']:.2%} |",
        "", "## Frontier Control", "",
        f"The R10-R14 common window is {aligned.index.min()} to {aligned.index.max()} ({len(aligned)} months; "
        f"approximately {len(aligned) // 120} independent ten-year windows). Fixed 0%-5% China weights were very "
        "close to the observed market-weight control. None of the nine fixed 10%-20% cells improved CAGR or "
        "return/risk.", "",
        "This is stronger falsification evidence for a large unconditional fixed China weight. It is not a test of a "
        "valuation-conditioned or macro-conditioned allocation rule.", "", "## Evidence Boundary", "",
        f"In the common {factor_frame.index.min()} to {factor_frame.index.max()} factor-index window, the equal China "
        f"Value/Quality blend produced {factor_diagnostic['china_qv_equal']['cagr']:.2%} CAGR, "
        f"{factor_diagnostic['china_qv_equal']['annualized_volatility']:.2%} volatility and "
        f"{factor_diagnostic['china_qv_equal']['maximum_drawdown']:.2%} maximum drawdown versus "
        f"{factor_diagnostic['china']['cagr']:.2%}, {factor_diagnostic['china']['annualized_volatility']:.2%} and "
        f"{factor_diagnostic['china']['maximum_drawdown']:.2%} for broad China. This is index-level discovery only; "
        "an owner-eligible vehicle or direct implementation has not been established.", "",
        f"Across the 15 positive-dose R10-R14 cells, the QV index blend improved CAGR versus the observed market-weight "
        f"control in {len([cell for cell in factor_frontier if cell['qv_changes_vs_market_weight_control']['cagr'] > 0])} "
        f"cells and return/risk in {len([cell for cell in factor_frontier if cell['qv_changes_vs_market_weight_control']['return_to_risk'] > 0])}. "
        f"Exactly {len(qv_confident)} cells had a positive fifth-percentile paired block-bootstrap return difference. "
        "The blend is reset 50/50 monthly and the test excludes product and rebalancing costs. This nominates an "
        "implementation-feasibility question; it does not admit the sleeve.", "",
        "- MSCI China begins in 2000-12 levels, so this is a roughly 25.5-year history, not a century panel.",
        "- Provider pre-launch history may be backtested; it is stress/discovery evidence, not PIT alpha evidence.",
        "- Raw index levels remain private under the source terms; this memo publishes derived statistics only.",
        "- Exact product costs, tax, spreads and prospective evidence remain downstream gates.",
    ]
    MEMO.write_text("\n".join(lines) + "\n", encoding="ascii")
    print(json.dumps(result["summary"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
