#!/usr/bin/env python3
"""Execute the one-shot Program A v2 era-available adaptive falsification."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import median
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.v15_adaptive_translator_v2 import (  # noqa: E402
    SLEEVES, anchor_weights, band_trigger, central_returns, choose_transfer, execute_rebalance,
    outcome_column, payout_proxy, shrunk_covariance,
)
from app.fund_policy.v15_era_outcome_panel_v2 import (  # noqa: E402
    carry_forward_quarterly, monthly_last, spf_long_term_inflation,
)


OWNER = API / ".fund-account-truth/pilot_project_owner_personal_fund"
PANEL = OWNER / "v15-program-a-era-outcomes-v2/era-outcome-panels.csv"
PANEL_LINEAGE = OWNER / "v15-program-a-era-outcomes-v2/lineage.json"
PAYOUT = OWNER / "v15-program-a-equity-payout-v2/equity-price-and-total-return.csv"
SOURCE = OWNER / "v15-program-a-era-sources-v2"
EONIA = OWNER / "d4-extended-sources-v1/ecb_cash/eonia.csv"
ESTR = OWNER / "d4-source-continuation-v1/ecb_cash/estr.csv"
FRONTIER = ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json"
PREREG = ROOT / "docs/fund/v15-program-a-adaptive-translator-preregistration-v2-2026-08-21.md"
OUTPUT = OWNER / "v15-program-a-adaptive-result-v2"
PUBLIC = ROOT / "docs/fund/v15-program-a-adaptive-falsification-result-v2-2026-08-21.json"
FOLD_STARTS = tuple(f"{year}-07" for year in (2002, 2005, 2008, 2011, 2014, 2017, 2020, 2023))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def add_month(month: str, count: int = 1) -> str:
    year, number = (int(part) for part in month.split("-"))
    total = year * 12 + number - 1 + count
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def payout_monthly(rows: list[dict[str, str]]) -> dict[str, float]:
    grouped = {symbol: [] for symbol in ("SPY", "EFA", "EEM")}
    for row in rows:
        grouped[row["symbol"]].append(row)
    monthly: dict[str, dict[str, tuple[float, float]]] = {}
    for symbol, selected in grouped.items():
        price = monthly_last(selected, "date", "close")
        total = monthly_last(selected, "date", "close_tr")
        for month in set(price) & set(total):
            monthly.setdefault(month, {})[symbol] = (price[month], total[month])
    return payout_proxy(monthly)


def cash_rates() -> dict[str, float]:
    output = {}
    for row in read_csv(EONIA):
        output[row["TIME_PERIOD"][:7]] = float(row["OBS_VALUE"]) / 100.0
    for row in read_csv(ESTR):
        output[row["TIME_PERIOD"][:7]] = float(row["OBS_VALUE"]) / 100.0
    return output


def max_drawdown(returns: list[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in returns:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1.0)
    return worst


def metrics(returns: list[float], turnover: float, cost: float, equity_weights: list[float], actions: int) -> dict[str, float | int]:
    wealth = math.prod(1.0 + value for value in returns)
    return {
        "wealth": wealth, "annualized_geometric_return": wealth ** (12.0 / len(returns)) - 1.0,
        "annualized_volatility": float(np.std(returns, ddof=1) * math.sqrt(12.0)),
        "maximum_drawdown": max_drawdown(returns), "annualized_turnover": turnover * 12.0 / len(returns),
        "total_cost": cost, "average_equity_weight": float(np.mean(equity_weights)), "action_count": actions,
    }


def simulate_fold(
    panel: dict[str, np.ndarray], months: list[str], start: str, anchor: np.ndarray,
    feature: dict[str, np.ndarray],
) -> dict[str, object]:
    horizon = [add_month(start, offset) for offset in range(1, 37)]
    if any(month not in panel for month in horizon):
        raise ValueError(f"fold outcome is incomplete: {start}")
    baseline_w = anchor.copy(); adaptive_w = anchor.copy(); active_target = anchor.copy()
    baseline_returns: list[float] = []; adaptive_returns: list[float] = []
    baseline_turnover = adaptive_turnover = baseline_cost = adaptive_cost = 0.0
    baseline_equity = []; adaptive_equity = []; pending = None; pending_count = 0; actions = 0
    decisions = {add_month(start, offset) for offset in range(0, 36, 3)}
    for month in horizon:
        decision_month = add_month(month, -1)
        adaptive_target = adaptive_w.copy()
        if decision_month in decisions:
            history_months = [candidate for candidate in months if candidate <= decision_month][-36:]
            if decision_month not in feature or len(history_months) < 12:
                signal = {"status": "ABSTAIN_MISSING"}
            else:
                history = [panel[candidate] for candidate in history_months]
                signal = choose_transfer(anchor, feature[decision_month], shrunk_covariance(history))
            direction = signal.get("direction") if signal["status"] == "TRANSFER" else None
            if direction is not None and direction == pending:
                pending_count += 1
            elif direction is not None:
                pending, pending_count = direction, 1
            else:
                pending, pending_count = None, 0
            desired = np.asarray(signal["target"]) if direction is not None and pending_count >= 2 else anchor
            proposed = active_target + 0.25 * (desired - active_target)
            if not np.allclose(proposed, active_target, atol=1e-15):
                adaptive_target = proposed
                active_target = proposed
                actions += 1
        baseline_target = anchor if band_trigger(baseline_w, anchor, month) else baseline_w
        sleeve_return = panel[month]
        base_return, baseline_next, base_turnover, base_cost = execute_rebalance(
            baseline_w, baseline_target, sleeve_return
        )
        adaptive_return, adaptive_next, adaptive_month_turnover, adaptive_month_cost = execute_rebalance(
            adaptive_w, adaptive_target, sleeve_return
        )
        if base_turnover > 0.25 + 1e-12 or adaptive_month_turnover > 0.25 + 1e-12:
            raise ValueError("monthly turnover cap breached")
        baseline_returns.append(base_return); adaptive_returns.append(adaptive_return)
        baseline_turnover += base_turnover; adaptive_turnover += adaptive_month_turnover
        baseline_cost += base_cost; adaptive_cost += adaptive_month_cost
        baseline_equity.append(float(baseline_target[0])); adaptive_equity.append(float(adaptive_target[0]))
        baseline_w = baseline_next; adaptive_w = adaptive_next
    base = metrics(baseline_returns, baseline_turnover, baseline_cost, baseline_equity, 0)
    adaptive = metrics(adaptive_returns, adaptive_turnover, adaptive_cost, adaptive_equity, actions)
    return {
        "start": start, "end": horizon[-1], "baseline": base, "adaptive": adaptive,
        "wealth_regret": float(adaptive["wealth"]) - float(base["wealth"]),
        "drawdown_difference": float(adaptive["maximum_drawdown"]) - float(base["maximum_drawdown"]),
        "equity_weight_difference": float(adaptive["average_equity_weight"]) - float(base["average_equity_weight"]),
    }


def lower_bootstrap(values: list[float]) -> float:
    rng = random.Random(20260821)
    draws = sorted(sum(rng.choice(values) for _ in values) / len(values) for _ in range(10000))
    return draws[999]


def main() -> int:
    if OUTPUT.exists() or PUBLIC.exists():
        raise FileExistsError("Program A adaptive falsification is one-shot")
    lineage = json.loads(PANEL_LINEAGE.read_text())
    if sha(PANEL) != lineage["panel_sha256"]:
        raise ValueError("era outcome panel hash differs")
    raw = read_csv(PANEL)
    panel_rows: dict[str, dict[str, np.ndarray]] = {}
    for row in raw:
        panel_rows.setdefault(row["panel"], {})[row["month"]] = np.asarray(
            [float(row[outcome_column(sleeve)]) for sleeve in SLEEVES]
        )
    months = sorted(next(iter(panel_rows.values())))

    payout = payout_monthly(read_csv(PAYOUT))
    spf = spf_long_term_inflation(str(SOURCE / "ecb-spf.zip"))
    nominal = {row["observation_date"][:7]: float(row["IRLTLT01EZM156N"]) / 100.0 for row in read_csv(SOURCE / "euro-nominal-10y.csv") if row["IRLTLT01EZM156N"] not in ("", ".")}
    all_months = sorted(set(payout) | set(nominal))
    expected_inflation = carry_forward_quarterly({key: value / 100.0 for key, value in spf.items()}, all_months)
    cash = cash_rates()
    cash = carry_forward_quarterly(cash, all_months)
    feature = {}
    payout_order = sorted(payout)
    for month in sorted(set(payout) & set(nominal) & set(expected_inflation) & set(cash)):
        prior = [payout[item] for item in payout_order if item < month][-120:]
        payout_median = median(prior) if len(prior) == 120 else None
        feature[month] = central_returns(payout=payout[month], payout_median=payout_median, inflation=expected_inflation[month], nominal_yield=nominal[month], cash_rate=cash[month])

    frontier = json.loads(FRONTIER.read_text())
    anchors = {}
    for point in frontier["points"]:
        anchors[point["point_id"]] = anchor_weights(
            point["composition"]["sleeve_order"],
            point["composition"]["binary64_weights"],
        )

    results = {}
    for panel_name, panel in panel_rows.items():
        results[panel_name] = {}
        for point_id, anchor in anchors.items():
            folds = [simulate_fold(panel, months, start, anchor, feature) for start in FOLD_STARTS]
            regrets = [float(fold["wealth_regret"]) for fold in folds]
            results[panel_name][point_id] = {
                "folds": folds, "positive_fold_count": sum(value > 0 for value in regrets),
                "median_wealth_regret": median(regrets), "lower_80_bootstrap_mean_regret": lower_bootstrap(regrets),
                "aggregate_wealth_regret": math.prod(float(fold["adaptive"]["wealth"]) for fold in folds) - math.prod(float(fold["baseline"]["wealth"]) for fold in folds),
                "worst_drawdown_difference": min(float(fold["drawdown_difference"]) for fold in folds),
                "mean_equity_weight_difference": float(np.mean([fold["equity_weight_difference"] for fold in folds])),
                "maximum_annualized_turnover": max(float(fold["adaptive"]["annualized_turnover"]) for fold in folds),
                "action_count": sum(int(fold["adaptive"]["action_count"]) for fold in folds),
            }
    verdicts = {}
    for point_id in anchors:
        pair = [results[panel][point_id] for panel in sorted(results)]
        signs = [math.copysign(1, item["aggregate_wealth_regret"]) for item in pair if item["aggregate_wealth_regret"] != 0]
        passed = all(
            item["positive_fold_count"] >= 6 and item["median_wealth_regret"] > 0 and item["lower_80_bootstrap_mean_regret"] > 0
            and item["worst_drawdown_difference"] >= -0.02 and item["maximum_annualized_turnover"] <= 0.25
            and item["mean_equity_weight_difference"] <= 0.005
            for item in pair
        ) and len(set(signs)) <= 1
        verdicts[point_id] = "ADMIT_PROSPECTIVE_PAPER_RESEARCH" if passed else "REJECT_HISTORICAL_TRANSLATOR"
    result = {
        "schema_version": "1.0", "artifact": "v15_program_a_adaptive_falsification_result_v2",
        "status": "COMPLETE", "verdicts": verdicts, "results": results,
        "bindings": {"panel": sha(PANEL), "panel_lineage": sha(PANEL_LINEAGE), "payout": sha(PAYOUT), "frontier": sha(FRONTIER), "preregistration": sha(PREREG)},
        "limitations": ["historical_test_is_pseudo_OOS_and_method_was_designed_with_knowledge_of_financial_history", "pre_2006_linker_and_pre_2008_commodity_paths_are_proxies", "eight_folds_detect_only_large_stable_effects"],
        "authority": {"prospective_paper_research": any(value.startswith("ADMIT") for value in verdicts.values()), "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    encoded = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    OUTPUT.mkdir(mode=0o700, parents=True); (OUTPUT / "result.json").write_bytes(encoded)
    PUBLIC.write_bytes(encoded)
    print(json.dumps({"status": result["status"], "verdicts": verdicts, "sha256": hashlib.sha256(encoded).hexdigest()}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
