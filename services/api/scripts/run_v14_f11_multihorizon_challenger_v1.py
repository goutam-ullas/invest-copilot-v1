#!/usr/bin/env python3
"""Run the frozen V14 F11 12/24/36-month historical challenger."""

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

from app.fund_policy.joint_risk_sampling_v1 import stationary_block_indexes  # noqa: E402
from app.fund_policy.policy_band_simulation_v1 import simulate_policy_band_path  # noqa: E402


PANEL = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
PANEL_MANIFEST = ROOT / "docs/fund/v14-extended-modern-joint-panel-manifest-v1-2026-08-21.json"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
PREREG = ROOT / "docs/fund/v14-f11-multihorizon-challenger-preregistration-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/v14-f11-multihorizon-challenger-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/v14-f11-multihorizon-challenger-result-v1-2026-08-21.md"
RECORDS = ROOT / "docs/fund/v14-f11-multihorizon-origin-scores-v1-2026-08-21.csv"
ASSETS = (
    "return_global_equity", "return_nominal_government_bonds",
    "return_inflation_linked_bonds", "return_gold",
    "return_broad_commodities", "return_cash",
)
HORIZONS = (12, 24, 36)
MODELS = ("F8_like", "F11_full_mechanics")
PATHS = 2_000
MINIMUM_HISTORY = 48


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def crps(samples: np.ndarray, observed: float) -> float:
    ordered = np.sort(samples)
    count = len(ordered)
    spread = np.sum(
        (2 * np.arange(1, count + 1) - count - 1) * ordered
    ) / (count * count)
    return float(np.mean(np.abs(ordered - observed)) - spread)


def compound(values: np.ndarray) -> float:
    return float(np.prod(1 + values) - 1)


def annualized_real_return(nominal_total: float, inflation_total: float, months: int) -> float:
    years = months / 12
    real_wealth = (1 + nominal_total) / (1 + inflation_total)
    return float(real_wealth ** (1 / years) - 1)


def score(samples: np.ndarray, actual: float) -> dict[str, float]:
    median = float(np.median(samples))
    return {
        "crps": crps(samples, actual),
        "absolute_error": abs(median - actual),
        "bias": median - actual,
        "covered_50": float(np.quantile(samples, .25) <= actual <= np.quantile(samples, .75)),
        "covered_90": float(np.quantile(samples, .05) <= actual <= np.quantile(samples, .95)),
    }


def conservative_nonoverlap_count(origin_indexes: list[int], horizon: int) -> int:
    count = 0
    next_eligible = -1
    for index in origin_indexes:
        if index >= next_eligible:
            count += 1
            next_eligible = index + horizon
    return count


def run() -> tuple[pd.DataFrame, dict[str, object]]:
    panel = pd.read_csv(PANEL)
    panel["published"] = pd.to_datetime(panel.first_release_available_at, utc=True)
    frontier = json.loads(WEIGHTS.read_text())["points"]
    order = (
        "global_equity", "nominal_bonds", "inflation_linked_bonds",
        "gold", "broad_commodities", "cash",
    )
    weights = {
        point: np.array([item["weights"][name] for name in order])
        for point, item in frontier.items()
    }
    records: list[dict[str, object]] = []
    eligible_indexes: dict[int, list[int]] = {horizon: [] for horizon in HORIZONS}
    for horizon in HORIZONS:
        for origin_index in range(MINIMUM_HISTORY - 1, len(panel) - horizon, 3):
            origin_month = str(panel.iloc[origin_index].month)
            cutoff = pd.Period(origin_month, freq="M").end_time.tz_localize("UTC")
            history = panel.iloc[:origin_index + 1]
            history = history[history.published <= cutoff]
            if len(history) < MINIMUM_HISTORY:
                continue
            eligible_indexes[horizon].append(origin_index)
            future = panel.iloc[origin_index + 1:origin_index + horizon + 1]
            asset_logs = np.log1p(history[list(ASSETS)].to_numpy())
            inflation_logs = np.log1p(history.inflation_first_release_monthly.to_numpy())
            asset_residuals = asset_logs - asset_logs.mean(axis=0)
            inflation_residuals = inflation_logs - inflation_logs.mean()
            seed = int(hashlib.sha256(f"{origin_month}:{horizon}".encode()).hexdigest()[:16], 16)
            rng = np.random.default_rng(seed)
            starts = rng.integers(0, len(history), size=PATHS)
            circular = (starts[:, None] + np.arange(horizon)[None, :]) % len(history)
            f8_asset_paths = np.expm1(asset_residuals[circular] + asset_logs.mean(axis=0))
            fixed_inflation = float(np.expm1(inflation_logs.mean() * horizon))

            joint_residuals = np.column_stack([asset_residuals, inflation_residuals])
            stationary = stationary_block_indexes(
                len(history), paths=PATHS, months=horizon,
                expected_block_length=12, seed=seed + 1,
            )
            joint_mean = np.append(asset_logs.mean(axis=0), inflation_logs.mean())
            f11_paths = np.expm1(joint_residuals[stationary] + joint_mean)

            actual_assets = future[list(ASSETS)].to_numpy()
            actual_inflation = compound(future.inflation_revised_monthly.to_numpy())
            for point, weight in weights.items():
                actual_policy = simulate_policy_band_path(actual_assets, weight)
                actual_real = annualized_real_return(
                    compound(np.asarray(actual_policy["monthly_returns"])),
                    actual_inflation, horizon,
                )
                f8_nominal = np.prod(1 + f8_asset_paths @ weight, axis=1) - 1
                f8_samples = np.power((1 + f8_nominal) / (1 + fixed_inflation), 12 / horizon) - 1
                f11_samples = np.empty(PATHS)
                for path_number in range(PATHS):
                    sampled_inflation = compound(f11_paths[path_number, :, -1])
                    policy = simulate_policy_band_path(
                        f11_paths[path_number, :, :-1], weight
                    )
                    f11_samples[path_number] = annualized_real_return(
                        compound(np.asarray(policy["monthly_returns"])),
                        sampled_inflation, horizon,
                    )
                for model, samples in zip(MODELS, (f8_samples, f11_samples), strict=True):
                    records.append({
                        "horizon_months": horizon,
                        "origin_month": origin_month,
                        "origin_index": origin_index,
                        "point": point,
                        "model": model,
                        "history_rows": len(history),
                        "source_kind_at_origin": str(panel.iloc[origin_index].source_kind),
                        "actual_annualized_real_return": actual_real,
                        **score(np.asarray(samples), actual_real),
                    })
    result = pd.DataFrame(records)
    counts = {
        str(horizon): {
            "raw_quarterly_origins": len(eligible_indexes[horizon]),
            "conservative_nonoverlapping_origins": conservative_nonoverlap_count(
                eligible_indexes[horizon], horizon
            ),
        }
        for horizon in HORIZONS
    }
    return result, counts


def main() -> None:
    records, counts = run()
    records.to_csv(RECORDS, index=False)
    horizon_results: dict[str, object] = {}
    for horizon in HORIZONS:
        subset = records[records.horizon_months == horizon]
        point_results: dict[str, object] = {}
        improved_points = 0
        for point in sorted(subset.point.unique()):
            point_results[point] = {}
            for model in MODELS:
                item = subset[(subset.point == point) & (subset.model == model)]
                point_results[point][model] = {
                    "mean_crps": float(item.crps.mean()),
                    "median_absolute_error": float(item.absolute_error.median()),
                    "mean_bias": float(item.bias.mean()),
                    "coverage_50": float(item.covered_50.mean()),
                    "coverage_90": float(item.covered_90.mean()),
                }
            if (
                point_results[point]["F11_full_mechanics"]["mean_crps"]
                < point_results[point]["F8_like"]["mean_crps"]
            ):
                improved_points += 1
        pooled = {
            model: {
                metric: float(subset[subset.model == model][metric].mean())
                for metric in ("crps", "absolute_error", "bias", "covered_50", "covered_90")
            }
            for model in MODELS
        }
        f11 = pooled["F11_full_mechanics"]
        enough = counts[str(horizon)]["conservative_nonoverlapping_origins"] >= 10
        calibrated_candidate = (
            enough and improved_points >= 5
            and .80 <= f11["covered_90"] <= .98
            and .35 <= f11["covered_50"] <= .65
        )
        horizon_results[str(horizon)] = {
            "status": (
                "CALIBRATED_FORECAST_CANDIDATE"
                if calibrated_candidate else "DESCRIPTIVE_CHALLENGER_ONLY"
            ),
            "counts": counts[str(horizon)],
            "improved_frontier_points": improved_points,
            "pooled": pooled,
            "point_results": point_results,
        }
    result = {
        "artifact": "v14_f11_multihorizon_challenger_result_v1",
        "status": "HISTORICAL_CHALLENGER_COMPLETE",
        "horizon_results": horizon_results,
        "bindings": {
            "panel": sha(PANEL), "panel_manifest": sha(PANEL_MANIFEST),
            "weights": sha(WEIGHTS), "preregistration": sha(PREREG),
            "origin_records": sha(RECORDS),
        },
        "claim_boundary": {
            "historical_future_blind_not_genuinely_untouched": True,
            "ten_year_calibration": False,
            "expected_return_skill": False,
            "selection": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }
    OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    lines = [
        "# V14 F11 Multi-Horizon Challenger Result v1", "",
        "**Status: historical challenger complete.**", "",
        "| Horizon | Conservative / raw origins | F11 CRPS | F8-like CRPS | F11 50% / 90% coverage | Improved points | Disposition |",
        "|---:|---:|---:|---:|---:|---:|---|",
    ]
    for horizon in HORIZONS:
        item = horizon_results[str(horizon)]
        count = item["counts"]
        f11 = item["pooled"]["F11_full_mechanics"]
        f8 = item["pooled"]["F8_like"]
        lines.append(
            f"| {horizon // 12}y | {count['conservative_nonoverlapping_origins']} / {count['raw_quarterly_origins']} "
            f"| {f11['crps']:.4f} | {f8['crps']:.4f} "
            f"| {f11['covered_50']:.1%} / {f11['covered_90']:.1%} "
            f"| {item['improved_frontier_points']}/7 | {item['status']} |"
        )
    lines += [
        "",
        "The extended panel increases feedback at one year but does not create independent decades. Each horizon is judged separately; no shorter-horizon result calibrates ten-year performance.",
        "",
        "No selection, allocation, deployment, orders, or trades are authorized.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({
        "result_sha256": sha(OUT),
        "dispositions": {key: value["status"] for key, value in horizon_results.items()},
        "counts": counts,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
