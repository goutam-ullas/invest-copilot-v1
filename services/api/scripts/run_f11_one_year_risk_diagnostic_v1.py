#!/usr/bin/env python3
"""Run the frozen F11 one-year real-return risk diagnostic."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.joint_risk_sampling_v1 import stationary_block_indexes
from app.fund_policy.policy_band_simulation_v1 import simulate_policy_band_path

PANEL = ROOT / "docs/fund/f11-modern-joint-risk-panel-v1-2026-08-21.csv"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
PREREG = ROOT / "docs/fund/f11-one-year-risk-diagnostic-preregistration-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/f11-one-year-risk-diagnostic-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/f11-one-year-risk-diagnostic-result-v1-2026-08-21.md"
RECORDS = ROOT / "docs/fund/f11-one-year-risk-diagnostic-origin-scores-v1-2026-08-21.csv"
ASSETS = ("return_global_equity", "return_nominal_government_bonds", "return_inflation_linked_bonds", "return_gold", "return_broad_commodities", "return_cash")
MODELS = ("F8_like", "F11_sampling", "F11_full_mechanics")


def crps(samples: np.ndarray, observed: float) -> float:
    x = np.sort(samples)
    n = len(x)
    spread = np.sum((2 * np.arange(1, n + 1) - n - 1) * x) / (n * n)
    return float(np.mean(np.abs(x - observed)) - spread)


def cagr(values: np.ndarray) -> float:
    return float(np.prod(1 + values) - 1)


def real_return(nominal: float, inflation: float) -> float:
    return float((1 + nominal) / (1 + inflation) - 1)


def score(samples: np.ndarray, actual: float) -> dict[str, float]:
    median = float(np.median(samples))
    return {"crps": crps(samples, actual), "absolute_error": abs(median - actual), "bias": median - actual, "covered_50": float(np.quantile(samples, .25) <= actual <= np.quantile(samples, .75)), "covered_90": float(np.quantile(samples, .05) <= actual <= np.quantile(samples, .95))}


def main() -> None:
    panel = pd.read_csv(PANEL)
    panel["published"] = pd.to_datetime(panel.hicp_first_release_published_at, utc=True)
    frontier = json.loads(WEIGHTS.read_text())["points"]
    weights = {point: np.array([item["weights"][name] for name in ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash")]) for point, item in frontier.items()}
    rows = []
    for origin_index in range(47, len(panel) - 12, 3):
        origin_month = panel.iloc[origin_index].month
        cutoff = pd.Period(origin_month, freq="M").end_time.tz_localize("UTC")
        history = panel.iloc[:origin_index + 1]
        history = history[history.published <= cutoff]
        if len(history) < 48:
            continue
        future = panel.iloc[origin_index + 1:origin_index + 13]
        asset_logs = np.log1p(history[list(ASSETS)].to_numpy())
        inflation_logs = np.log1p(history.inflation_first_release_monthly.to_numpy())
        asset_residuals = asset_logs - asset_logs.mean(axis=0)
        inflation_residuals = inflation_logs - inflation_logs.mean()
        seed = int(hashlib.sha256(origin_month.encode()).hexdigest()[:16], 16)
        rng = np.random.default_rng(seed)
        starts = rng.integers(0, len(history), size=2000)
        circular = (starts[:, None] + np.arange(12)[None, :]) % len(history)
        f8_asset_paths = np.expm1(asset_residuals[circular] + asset_logs.mean(axis=0))
        fixed_inflation = float(np.expm1(inflation_logs.mean() * 12))
        joint_residuals = np.column_stack([asset_residuals, inflation_residuals])
        stationary = stationary_block_indexes(len(history), paths=2000, months=12, expected_block_length=12, seed=seed + 1)
        joint_mean = np.append(asset_logs.mean(axis=0), inflation_logs.mean())
        f11_paths = np.expm1(joint_residuals[stationary] + joint_mean)
        actual_assets = future[list(ASSETS)].to_numpy()
        actual_inflation = cagr(future.inflation_revised_monthly.to_numpy())
        for point, weight in weights.items():
            actual_policy = simulate_policy_band_path(actual_assets, weight)
            actual_real = real_return(cagr(np.array(actual_policy["monthly_returns"])), actual_inflation)
            f8_samples, f11_samples, full_samples = [], [], []
            for path_number in range(2000):
                f8_nominal = cagr(f8_asset_paths[path_number] @ weight)
                f8_samples.append(real_return(f8_nominal, fixed_inflation))
                sampled_inflation = cagr(f11_paths[path_number, :, -1])
                f11_nominal = cagr(f11_paths[path_number, :, :-1] @ weight)
                f11_samples.append(real_return(f11_nominal, sampled_inflation))
                policy = simulate_policy_band_path(f11_paths[path_number, :, :-1], weight)
                full_samples.append(real_return(cagr(np.array(policy["monthly_returns"])), sampled_inflation))
            for model, samples in zip(MODELS, (f8_samples, f11_samples, full_samples), strict=True):
                rows.append({"origin_month": origin_month, "point": point, "model": model, "history_rows": len(history), "actual_real_return": actual_real, **score(np.asarray(samples), actual_real)})
    records = pd.DataFrame(rows)
    records.to_csv(RECORDS, index=False)
    summary = {}
    for point in weights:
        summary[point] = {}
        for model in MODELS:
            item = records[(records.point == point) & (records.model == model)]
            summary[point][model] = {"mean_crps": float(item.crps.mean()), "median_absolute_error": float(item.absolute_error.median()), "bias": float(item.bias.mean()), "coverage_50": float(item.covered_50.mean()), "coverage_90": float(item.covered_90.mean())}
    improved_points = sum(summary[p]["F11_full_mechanics"]["mean_crps"] < summary[p]["F8_like"]["mean_crps"] for p in weights)
    pooled = {model: {metric: float(records[records.model == model][metric].mean()) for metric in ("crps", "absolute_error", "bias", "covered_50", "covered_90")} for model in MODELS}
    f8_coverage, f11_coverage = pooled["F8_like"]["covered_90"], pooled["F11_full_mechanics"]["covered_90"]
    promising = pooled["F11_full_mechanics"]["crps"] < pooled["F8_like"]["crps"] and improved_points >= 5 and f11_coverage >= f8_coverage - .05
    status = "PROMISING_SHORT_HORIZON" if promising else "INCONCLUSIVE_LOW_POWER"
    origins = int(records.origin_month.nunique())
    result = {"artifact": "f11_one_year_risk_diagnostic_result_v1", "status": status, "raw_quarterly_origins": origins, "maximum_non_overlapping_one_year_origins": len(panel) // 12, "improved_frontier_points": improved_points, "pooled": pooled, "point_results": summary, "bindings": {"panel": hashlib.sha256(PANEL.read_bytes()).hexdigest(), "preregistration": hashlib.sha256(PREREG.read_bytes()).hexdigest(), "origin_records": hashlib.sha256(RECORDS.read_bytes()).hexdigest()}, "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}}
    OUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    lines = ["# F11 One-Year Risk Diagnostic Result v1", "", f"**Status: {status}.**", "", "| Model | Mean CRPS | Mean abs. error | Bias | 50% / 90% coverage |", "|---|---:|---:|---:|---:|"]
    for model in MODELS:
        item = pooled[model]
        lines.append(f"| {model} | {item['crps']:.4f} | {item['absolute_error']:.2%} | {item['bias']:.2%} | {item['covered_50']:.1%} / {item['covered_90']:.1%} |")
    lines += ["", f"F11 full mechanics improved CRPS at {improved_points} of 7 frontier points across {origins} overlapping quarterly origins. No admission follows because the sample contains only {len(panel) // 12} maximum non-overlapping one-year outcomes.", "", "No selection, allocation, deployment, orders, or trades are authorized."]
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"status": status, "origins": origins, "improved_points": improved_points, "result_sha256": hashlib.sha256(OUT.read_bytes()).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
