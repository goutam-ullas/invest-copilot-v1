#!/usr/bin/env python3
"""Run the frozen 200-stock QV x R10/R12/R14 history and stress study."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean

import numpy as np
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
OUTPUT_ROOT = OWNER / "qv-r10-r14-history-v1"
PUBLIC = ROOT / "docs/fund/qv-r10-r14-history-forward-stress-result-v1-2026-08-22.json"
PRIVATE = OUTPUT_ROOT / "private-quarterly-paths-v1.json"
QV_PATH = OWNER / "qv-direct-index-v2/private-paths-v2.json"
EXACT_PANEL = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
EXTENDED_PANEL = OWNER / "strategic-outcomes/extended-panels-v1/extended-panels.csv"
FORWARD = ROOT / "docs/fund/f8-forward-frontier-decision-preview-v1-2026-08-20.json"
CURRENT_RECEIPT = ROOT / "docs/fund/qv-direct-index-current-candidate-receipt-v1-2026-08-22.json"
FF5 = OUTPUT_ROOT / "sources/F-F_Research_Data_5_Factors_2x3_CSV.zip"
JST = OWNER / "d4-source-data/jst-d4-normalized.csv"
AQR = OWNER / "d4-extended-sources-v1/aqr_commodities/commodities-long-run-monthly.xlsx"
GOLD = OWNER / "d4-extended-sources-v1/world_bank_gold/CMO-Historical-Data-Monthly.xlsx"

POINTS = {
    "R10": {"global_equity": 0.5409090909090909, "nominal_bonds": 0.17727272727272728, "inflation_linked_bonds": 0.07727272727272727, "gold": 0.07727272727272727, "broad_commodities": 0.05, "cash": 0.07727272727272727},
    "R12": {"global_equity": 0.675, "nominal_bonds": 0.14166666666666666, "inflation_linked_bonds": 0.041666666666666664, "gold": 0.05, "broad_commodities": 0.041666666666666664, "cash": 0.05},
    "R14": {"global_equity": 0.775, "nominal_bonds": 0.10833333333333334, "inflation_linked_bonds": 0.008333333333333333, "gold": 0.05, "broad_commodities": 0.008333333333333333, "cash": 0.05},
}
DOSES = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50)
COLUMNS = {
    "global_equity": "return_global_equity",
    "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds",
    "gold": "return_gold",
    "broad_commodities": "return_broad_commodities",
    "cash": "return_cash",
}
EXTENDED_VARIANT = "eq_55_35_10__gold_base__bond_D7_DE_NL_IT_equal"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def quarter_months(anchor: str) -> list[str]:
    start = date.fromisoformat(anchor)
    year, month = start.year, start.month
    output = []
    for _ in range(3):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return output


def read_panel(path: Path, variant: str | None = None) -> dict[str, dict[str, float]]:
    output = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if variant is not None and row.get("variant_id") != variant:
                continue
            output[row["month"]] = {asset: float(row[column]) for asset, column in COLUMNS.items()}
    return output


def read_ff5() -> dict[str, dict[str, float]]:
    with zipfile.ZipFile(FF5) as archive:
        name = archive.namelist()[0]
        lines = archive.read(name).decode("utf-8-sig").splitlines()
    output = {}
    for line in lines:
        fields = [item.strip() for item in line.split(",")]
        if len(fields) != 7 or len(fields[0]) != 6 or not fields[0].isdigit():
            continue
        month = f"{fields[0][:4]}-{fields[0][4:]}"
        output[month] = {
            "market": (float(fields[1]) + float(fields[6])) / 100.0,
            "hml": float(fields[3]) / 100.0,
            "rmw": float(fields[4]) / 100.0,
            "cash": float(fields[6]) / 100.0,
        }
    return output


def read_jst_us() -> dict[int, dict[str, float]]:
    raw = {}
    with JST.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["iso"] == "USA":
                raw[int(row["year"])] = {key: float(row[key]) for key in ("bond_tr", "bill_rate", "cpi") if row[key]}
    output = {}
    for year, values in raw.items():
        previous = raw.get(year - 1)
        if previous and "cpi" in previous and "cpi" in values and "bond_tr" in values:
            output[year] = {
                "bond": values["bond_tr"],
                "cash": values.get("bill_rate", 0.0),
                "inflation": values["cpi"] / previous["cpi"] - 1.0,
            }
    return output


def read_aqr_excess() -> dict[str, float]:
    sheet = load_workbook(AQR, read_only=True, data_only=True)["Commodities for the Long Run"]
    output = {}
    for row in sheet.iter_rows(min_row=12, values_only=True):
        if row[0] is None or row[1] is None:
            continue
        when = row[0]
        if isinstance(when, datetime):
            month = when.strftime("%Y-%m")
        else:
            month = str(when)[:7]
        try:
            output[month] = float(row[1])
        except (TypeError, ValueError):
            continue
    return output


def read_gold_returns() -> dict[str, float]:
    sheet = load_workbook(GOLD, read_only=True, data_only=True)["Monthly Prices"]
    levels = {}
    for row in sheet.iter_rows(min_row=7, values_only=True):
        token, value = row[0], row[69]
        if not isinstance(token, str) or "M" not in token:
            continue
        try:
            levels[f"{token[:4]}-{token[-2:]}"] = float(value)
        except (TypeError, ValueError):
            continue
    output = {}
    prior = None
    for month, level in sorted(levels.items()):
        if prior is not None:
            output[month] = level / prior - 1.0
        prior = level
    return output


def quarterly_factor(ff5: dict[str, dict[str, float]], anchor: str, field: str) -> float:
    return sum(ff5[month][field] for month in quarter_months(anchor))


def annual_to_monthly(value: float) -> float:
    if value <= -1.0:
        raise ValueError("annual return is invalid")
    return (1.0 + value) ** (1.0 / 12.0) - 1.0


def dotcom_panel(ff5: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    jst = read_jst_us()
    gold = read_gold_returns()
    aqr = read_aqr_excess()
    months = [f"{year:04d}-{month:02d}" for year in range(2000, 2003) for month in range(1, 13)]
    output = {}
    for month in months:
        year = int(month[:4])
        if month not in ff5 or month not in gold or month not in aqr or year not in jst:
            continue
        inflation_month = annual_to_monthly(jst[year]["inflation"])
        output[month] = {
            "global_equity": ff5[month]["market"],
            "nominal_bonds": annual_to_monthly(jst[year]["bond"]),
            "inflation_linked_bonds": (1.0 + inflation_month) * (1.02 ** (1.0 / 12.0)) - 1.0,
            "gold": gold[month],
            "broad_commodities": aqr[month] + ff5[month]["cash"],
            "cash": ff5[month]["cash"],
        }
    return output


def event_result(path: list[dict], anchors: set[str], key: str) -> dict[str, float | int | None]:
    from app.fund_policy.qv_frontier_history_v1 import compound, drawdown_details
    selected = [float(row[key]) for row in path if row["anchor"][:7] in anchors]
    if not selected:
        return {"observations": 0, "cumulative_return": None, "within_event_maximum_drawdown": None}
    return {
        "observations": len(selected),
        "cumulative_return": compound(selected),
        "within_event_maximum_drawdown": drawdown_details(selected)["maximum_drawdown"],
    }


def main() -> int:
    from app.fund_policy.qv_frontier_history_v1 import (
        active_summary,
        apply_active_overlay,
        block_bootstrap_metrics,
        compound,
        fit_factor_transport,
        metrics,
        rolling_windows,
    )

    if PUBLIC.exists() or PRIVATE.exists():
        raise FileExistsError("QV history/stress output already exists")
    exact = read_panel(EXACT_PANEL)
    extended = read_panel(EXTENDED_PANEL, EXTENDED_VARIANT)
    qv_rows = json.loads(QV_PATH.read_text(encoding="utf-8"))["rows"]
    ff5 = read_ff5()

    aligned = []
    for row in qv_rows:
        months = quarter_months(row["anchor"])
        if all(month in ff5 for month in months):
            aligned.append(row)
    active_usd = [row["arms"]["qv_direct_200"]["net_usd_return"] - row["arms"]["broad_cap"]["net_usd_return"] for row in aligned]
    factor_fit = fit_factor_transport(
        active_usd,
        [quarterly_factor(ff5, row["anchor"], "hml") for row in aligned],
        [quarterly_factor(ff5, row["anchor"], "rmw") for row in aligned],
    )
    active_eur = [row["arms"]["qv_direct_200"]["net_eur_return"] - row["arms"]["broad_cap"]["net_eur_return"] for row in qv_rows]
    alpha = active_summary(active_eur)

    paths: dict[str, list[dict]] = {f"{point}_Q{int(dose * 100):02d}": [] for point in POINTS for dose in DOSES}
    cash_path = []
    used_rows = []
    for row in qv_rows:
        if row["anchor"][:7] < "2007-10":
            continue
        months = quarter_months(row["anchor"])
        if any(month not in extended for month in months):
            continue
        base_by_point = {}
        for point, weights in POINTS.items():
            base_by_point[point] = compound([
                sum(weights[asset] * extended[month][asset] for asset in weights)
                for month in months
            ])
        cash_return = compound([extended[month]["cash"] for month in months])
        active = row["arms"]["qv_direct_200"]["net_eur_return"] - row["arms"]["broad_cap"]["net_eur_return"]
        record = {"anchor": row["anchor"], "cash": cash_return, "active_qv": active}
        used_rows.append(record)
        cash_path.append(cash_return)
        for point, weights in POINTS.items():
            for dose in DOSES:
                key = f"{point}_Q{int(dose * 100):02d}"
                paths[key].append({
                    "anchor": row["anchor"],
                    "return": apply_active_overlay(base_by_point[point], weights["global_equity"], dose, active),
                    "base_return": base_by_point[point],
                    "active_qv": active,
                    "base_source": "exact" if months[0] >= "2011-06" else "pre_inception_proxy",
                })

    exact_start = next(index for index, row in enumerate(used_rows) if row["anchor"][:7] >= "2012-10")
    forward_points = {row["point_id"]: row for row in json.loads(FORWARD.read_text(encoding="utf-8"))["points"]}
    current_maximum_name_weight = json.loads(CURRENT_RECEIPT.read_text(encoding="utf-8"))["weight_summary"]["maximum"]
    event_windows = {
        "gfc": {"2007-10", "2008-01", "2008-04", "2008-07", "2008-10", "2009-01"},
        "q4_2018": {"2018-10"},
        "covid_crash": {"2020-01"},
        "covid_rebound": {"2020-04", "2020-07", "2020-10"},
        "inflation_2022": {"2022-01", "2022-04", "2022-07", "2022-10"},
    }

    results = {}
    for point, weights in POINTS.items():
        f8 = forward_points[point]["forward_structural_simulation"]
        for dose in DOSES:
            key = f"{point}_Q{int(dose * 100):02d}"
            full_returns = [row["return"] for row in paths[key]]
            exact_returns = full_returns[exact_start:]
            exact_cash = cash_path[exact_start:]
            contribution_scale = weights["global_equity"] * dose
            results[key] = {
                "point": point,
                "qv_dose_of_equity": dose,
                "qv_weight_of_nav": contribution_scale,
                "global_equity_weight": weights["global_equity"],
                "remaining_global_equity_weight": weights["global_equity"] * (1.0 - dose),
                "current_candidate_concentration_translation": {
                    "maximum_single_name_weight_within_qv": current_maximum_name_weight,
                    "maximum_single_name_weight_of_total_nav": contribution_scale * current_maximum_name_weight,
                    "mechanical_current_target_translation_not_historical_or_forward_bound": True,
                },
                "weights_ex_qv_split": weights,
                "historical": {
                    "extended_2007_2026_hybrid": metrics(full_returns, cash_path),
                    "exact_common_2012_2026": metrics(exact_returns, exact_cash),
                    "exact_common_block_bootstrap_95": block_bootstrap_metrics(
                        exact_returns,
                        exact_cash,
                        seed=int.from_bytes(hashlib.sha256(key.encode("ascii")).digest()[:8], "big"),
                    ),
                    "rolling_exact": {str(years): rolling_windows(exact_returns, years) for years in (1, 3, 5, 7, 10)},
                },
                "named_events": {name: event_result(paths[key], anchors, "return") for name, anchors in event_windows.items()},
                "forward_nominal_annualized": {
                    "no_qv_alpha_baseline": {
                        "p05": f8["central_nominal"]["p05"],
                        "p50": f8["central_nominal"]["p50"],
                        "p95": f8["central_nominal"]["p95"],
                    },
                    "half_shrunk_historical_alpha_sensitivity": {
                        "lower": f8["central_nominal"]["p05"] + contribution_scale * 0.5 * alpha["normal_95_interval_lower"],
                        "central": f8["central_nominal"]["p50"] + contribution_scale * 0.5 * alpha["annualized_arithmetic_mean"],
                        "upper": f8["central_nominal"]["p95"] + contribution_scale * 0.5 * alpha["normal_95_interval_upper"],
                    },
                    "interpretation": "sensitivity_not_probability_distribution",
                },
            }

    for point in POINTS:
        baseline = results[f"{point}_Q00"]["historical"]["exact_common_2012_2026"]
        for dose in DOSES:
            key = f"{point}_Q{int(dose * 100):02d}"
            measured = results[key]["historical"]["exact_common_2012_2026"]
            results[key]["historical"]["delta_vs_same_point_q00"] = {
                field: float(measured[field]) - float(baseline[field])
                for field in ("cagr", "annualized_volatility", "cash_sharpe", "maximum_drawdown")
            }

    # Discovery-grade dot-com reconstruction, with QV transported through HML and RMW.
    dot_panel = dotcom_panel(ff5)
    dot_anchors = [f"{year:04d}-{month:02d}-02" for year, month in ((2000, 4), (2000, 7), (2000, 10), (2001, 1), (2001, 4), (2001, 7), (2001, 10), (2002, 1), (2002, 4), (2002, 7))]
    dotcom = {}
    for point, weights in POINTS.items():
        base = []
        transported_active = []
        for anchor in dot_anchors:
            months = quarter_months(anchor)
            base.append(compound([sum(weights[asset] * dot_panel[month][asset] for asset in weights) for month in months]))
            transported_active.append(
                factor_fit["quarterly_intercept"]
                + factor_fit["hml_loading"] * quarterly_factor(ff5, anchor, "hml")
                + factor_fit["rmw_loading"] * quarterly_factor(ff5, anchor, "rmw")
            )
        for dose in DOSES:
            key = f"{point}_Q{int(dose * 100):02d}"
            path = [apply_active_overlay(value, weights["global_equity"], dose, active) for value, active in zip(base, transported_active, strict=True)]
            from app.fund_policy.qv_frontier_history_v1 import drawdown_details
            dotcom[key] = {
                "cumulative_return": compound(path),
                "within_event_maximum_drawdown": drawdown_details(path)["maximum_drawdown"],
                "base_cumulative_return": compound(base),
                "transported_qv_active_cumulative_sum": sum(transported_active),
            }

    broad = np.asarray([row["arms"]["broad_cap"]["net_eur_return"] for row in qv_rows])
    active_array = np.asarray(active_eur)
    low, high = np.quantile(broad, [0.20, 0.80])
    analogues = {
        "crisis_annualized": float(np.mean(active_array[broad <= low]) * 4),
        "strong_equity_annualized": float(np.mean(active_array[broad >= high]) * 4),
        "all_history_annualized": alpha["annualized_arithmetic_mean"],
        "inflation_2022_sum": sum(row["active_qv"] for row in used_rows if row["anchor"][:4] == "2022"),
    }
    scenario_map = {
        "deflationary_credit_contraction": "crisis_annualized",
        "liquidity_crisis": "crisis_annualized",
        "stagflation_positive_stock_bond_correlation": "inflation_2022_sum",
        "fiscal_dominance_currency_debasement": "inflation_2022_sum",
        "disinflationary_growth": "strong_equity_annualized",
        "productivity_upside": "strong_equity_annualized",
        "inflationary_growth": "all_history_annualized",
        "prolonged_real_stagnation": "all_history_annualized",
    }
    scenario_stress = {}
    for point, weights in POINTS.items():
        base_scenarios = forward_points[point]["named_12m_scenarios_no_probabilities"]
        for dose in DOSES:
            key = f"{point}_Q{int(dose * 100):02d}"
            scale = weights["global_equity"] * dose
            scenario_stress[key] = {
                name: {
                    bound: value + scale * analogues[scenario_map[name]]
                    for bound, value in estimates.items()
                }
                for name, estimates in base_scenarios.items()
            }

    worst_active_year = None
    active_rolling_year = []
    for index in range(len(active_eur) - 3):
        value = sum(active_eur[index:index + 4])
        active_rolling_year.append((qv_rows[index]["anchor"], value))
    if active_rolling_year:
        worst_active_year = min(active_rolling_year, key=lambda item: item[1])

    PRIVATE.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    PRIVATE.write_text(json.dumps({"paths": paths}, sort_keys=True, separators=(",", ":")) + "\n", encoding="ascii")
    payload = {
        "artifact": "qv_r10_r14_history_forward_stress_result_v1",
        "as_of_date": "2026-08-22",
        "status": "COMPLETE_RESEARCH_ONLY_NOT_ADMISSION_GRADE",
        "configurations": results,
        "dotcom_discovery_proxy": dotcom,
        "named_scenario_sensitivities": scenario_stress,
        "qv_active_evidence": {
            "summary_eur": alpha,
            "factor_transport_usd": factor_fit,
            "conditional_analogues": analogues,
            "worst_rolling_four_quarter_active_sum": {"start_anchor": worst_active_year[0], "value": worst_active_year[1]} if worst_active_year else None,
            "worst_quarter_active": min(active_eur),
            "best_quarter_active": max(active_eur),
        },
        "coverage": {
            "extended_hybrid": f"{used_rows[0]['anchor']}..{used_rows[-1]['anchor']}",
            "exact_common": f"{used_rows[exact_start]['anchor']}..{used_rows[-1]['anchor']}",
            "qv_pit_observations": len(qv_rows),
            "extended_quarterly_observations": len(used_rows),
            "exact_common_quarterly_observations": len(used_rows) - exact_start,
            "dotcom_quarterly_observations": len(dot_anchors),
        },
        "evidence_boundaries": {
            "exact_common": "exact strategic sleeve history plus PIT 200-stock QV history; post-result structural sensitivity",
            "gfc": "PIT 200-stock QV history plus pre-inception strategic sleeve proxies",
            "dotcom": "discovery-grade USD strategic reconstruction plus HML/RMW factor transport; not the 200-stock portfolio",
            "forward": "F8 structural base plus no-alpha and half-shrunk historical-alpha sensitivity; not a prediction guarantee",
            "scenario": "conditional analogue sensitivity with no assigned probabilities",
        },
        "return_convention_reconciliation": {
            "exact_and_gfc": "EUR total returns after research-model QV costs",
            "dotcom_equity_cash": "USD total return",
            "dotcom_bonds_gold": "USD nominal total-return proxies",
            "dotcom_commodities": "AQR excess return plus Fama-French cash to form a total-return proxy",
            "dotcom_inflation_bonds": "synthetic nominal return from observed inflation plus 2 percent annual real return; no duration shock",
            "cross_source_publication_status": "RECONCILED_WITH_EXPLICIT_NONCOMPARABILITY",
        },
        "content_sanity": {
            "qv_active_first_three": active_eur[:3],
            "qv_active_last_three": active_eur[-3:],
            "qv_active_minimum": min(active_eur),
            "qv_active_maximum": max(active_eur),
            "qv_active_positive_count": sum(value > 0 for value in active_eur),
            "qv_active_negative_count": sum(value < 0 for value in active_eur),
            "ff5_first_month": min(ff5),
            "ff5_last_month": max(ff5),
            "extended_first_month": min(extended),
            "extended_last_month": max(extended),
        },
        "source_bindings": {str(path.relative_to(ROOT)): sha256(path) for path in (QV_PATH, EXACT_PANEL, EXTENDED_PANEL, FORWARD, CURRENT_RECEIPT, FF5, JST, AQR, GOLD)},
        "limitations": [
            "The 200-stock construction and its compression threshold were evaluated after the broad QV result; favorable history cannot admit it.",
            "The exact common panel contains roughly one independent ten-year period; rolling-window counts are not independent sample counts.",
            "GFC strategic sleeve returns are pre-inception proxies even though the QV stock path is PIT.",
            "Dot-com factor transport has model and basis risk; its fit statistic and residual volatility must accompany every use.",
            "Forward QV alpha is unresolved: the historical mean confidence interval includes zero, so the no-alpha case is primary.",
            "Tax, exact transition costs, fractional-share eligibility and prospective tracking are not included in these return paths.",
            "Maximum drawdown and event drawdown are measured from quarter-end QV observations and can understate intra-quarter losses.",
        ],
        "disposition": {
            "research_question": "MEASURED",
            "selection": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "coverage": payload["coverage"], "qv_active_evidence": payload["qv_active_evidence"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
