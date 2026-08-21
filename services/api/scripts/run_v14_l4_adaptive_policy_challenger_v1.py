#!/usr/bin/env python3
"""Execute the frozen V14 three-asset-shadow adaptive-policy challenger."""

from __future__ import annotations

from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.adaptive_policy_challenger_v1 import (  # noqa: E402
    candidate_signal,
    crps,
    geometric,
    normalize_shadow,
    one_way_turnover,
    path_cagr,
    summarize_active,
)


DATA = API / ".fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
PREREG = ROOT / "docs/fund/v14-l4-adaptive-policy-challenger-preregistration-v1-2026-08-21.md"
JSON_OUT = ROOT / "docs/fund/v14-l4-adaptive-policy-challenger-result-v1-2026-08-21.json"
CSV_OUT = ROOT / "docs/fund/v14-l4-adaptive-policy-origin-scores-v1-2026-08-21.csv"
MEMO_OUT = ROOT / "docs/fund/v14-l4-adaptive-policy-challenger-result-v1-2026-08-21.md"

EXPECTED = {
    DATA: "b0ebb74a8d1b5b1bc9033fc46a6dcc578736afff8ce1e1086b7840f2649e79b3",
    WEIGHTS: "a2be2f17fb520cf680198c464b2bcf8cb947139ce775173935ff905c9dd12f08",
    PREREG: "331898bd766118532226bbd371c8a0e8a9f68a77d8b9af851a79ad67ce7b1f96",
}
POINTS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
HORIZONS = (1, 2, 3)
SIMULATIONS = 2_000
COST_PER_FULL_TURNOVER = .005


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def simulated_assets(history: np.ndarray, central: np.ndarray, seed: int) -> np.ndarray:
    logs = np.log1p(history)
    residuals = logs - logs.mean(axis=0)
    rng = np.random.Generator(np.random.PCG64(seed))
    starts = rng.integers(0, len(residuals) - 2, size=SIMULATIONS)
    indexes = starts[:, None] + np.arange(3)[None, :]
    return np.expm1(residuals[indexes] + np.log1p(central)[None, None, :])


def actual_cagr(asset_returns: np.ndarray, weights: np.ndarray, cost: float) -> float:
    portfolio = asset_returns @ weights
    wealth = (1 - cost) * float(np.prod(1 + portfolio))
    if wealth <= 0:
        raise ValueError("actual portfolio wealth is invalid")
    return wealth ** (1 / len(asset_returns)) - 1


def contribution_concentration(active: list[dict[str, Any]]) -> dict[str, Any]:
    positive = [row for row in active if float(row["actual_regret"]) > 0]
    total = sum(float(row["actual_regret"]) for row in positive)
    if total <= 0:
        return {"maximum_country_share": None, "maximum_decade_share": None}
    by_country, by_decade = defaultdict(float), defaultdict(float)
    for row in positive:
        by_country[str(row["iso"])] += float(row["actual_regret"])
        by_decade[str(row["decade"])] += float(row["actual_regret"])
    return {
        "maximum_country_share": max(by_country.values()) / total,
        "maximum_decade_share": max(by_decade.values()) / total,
        "largest_country": max(by_country, key=by_country.get),
        "largest_decade": max(by_decade, key=by_decade.get),
    }


def no_skill_null(pool: list[dict[str, Any]], action_count: int, point: str) -> dict[str, Any]:
    if action_count == 0 or action_count > len(pool):
        return {"replicates": 0, "median_mean_regret": None, "p10_mean_regret": None, "p90_mean_regret": None}
    seed = int.from_bytes(hashlib.sha256(f"V14-L4-NULL|{point}".encode()).digest()[:8], "big")
    rng = np.random.Generator(np.random.PCG64(seed))
    means = []
    for _ in range(1_000):
        chosen = rng.choice(len(pool), size=action_count, replace=False)
        regrets = []
        for index in chosen:
            options = pool[int(index)]["adjacent_actual_regrets"]
            regrets.append(float(options[int(rng.integers(0, len(options)))]["regret"]))
        means.append(float(np.mean(regrets)))
    return {
        "replicates": len(means),
        "median_mean_regret": float(np.median(means)),
        "p10_mean_regret": float(np.quantile(means, .10)),
        "p90_mean_regret": float(np.quantile(means, .90)),
    }


def main() -> None:
    for path, expected in EXPECTED.items():
        if sha(path) != expected:
            raise ValueError(f"bound input differs: {path.name}")
    required = ["iso", "year", "eq_tr", "bond_tr", "bill_rate", "bond_rate"]
    frame = pd.read_stata(DATA, columns=required, convert_categoricals=False)
    weights_doc = json.loads(WEIGHTS.read_text())
    shadow = {point: normalize_shadow(weights_doc["points"][point]["weights"]) for point in POINTS}
    adjacent = {
        point: [candidate for candidate in POINTS if abs(POINTS.index(candidate) - POINTS.index(point)) == 1]
        for point in POINTS
    }
    records: list[dict[str, Any]] = []
    null_pool: dict[str, list[dict[str, Any]]] = {point: [] for point in POINTS}
    skipped = defaultdict(int)
    preliminary: dict[tuple[str, str, int], str | None] = {}
    for iso, country in frame.groupby("iso", sort=True):
        country = country.sort_values("year").set_index("year")
        for origin in range(1890, 2018):
            history_years = list(range(origin - 19, origin + 1))
            outcome_years = list(range(origin + 1, origin + 4))
            if not set(history_years + outcome_years).issubset(country.index):
                skipped["missing_year"] += 1
                continue
            history = country.loc[history_years]
            future = country.loc[outcome_years]
            if history[required[2:]].isna().any().any() or future[["eq_tr", "bond_tr", "bill_rate"]].isna().any().any():
                skipped["missing_value"] += 1
                continue
            history_returns = history[["eq_tr", "bond_tr", "bill_rate"]].to_numpy(dtype=float)
            future_returns = future[["eq_tr", "bond_tr", "bill_rate"]].to_numpy(dtype=float)
            if (history_returns <= -1).any() or (future_returns <= -1).any():
                skipped["invalid_return"] += 1
                continue
            central = np.array([
                geometric(history_returns[:, 0]),
                float(history.bond_rate.iloc[-1]),
                float(history.bill_rate.iloc[-1]),
            ])
            if not np.isfinite(central).all() or (central <= -1).any():
                skipped["invalid_anchor"] += 1
                continue
            seed = int.from_bytes(hashlib.sha256(f"V14-L4|{iso}|{origin}".encode()).digest()[:8], "big")
            simulations = simulated_assets(history_returns, central, seed)
            for point in POINTS:
                base = shadow[point]
                options = []
                for candidate in adjacent[point]:
                    target = shadow[candidate]
                    turnover = one_way_turnover(base, target)
                    transition_cost = COST_PER_FULL_TURNOVER * turnover
                    base_forecast = path_cagr(simulations, base)
                    target_forecast = path_cagr(simulations, target, transition_cost)
                    regret = target_forecast - base_forecast
                    options.append({
                        "candidate": candidate,
                        "turnover": turnover,
                        "cost": transition_cost,
                        "regret_samples": regret,
                    })
                best = max(options, key=lambda item: (float(item["regret_samples"].mean()), item["candidate"]))
                proposed = best["candidate"] if candidate_signal(best["regret_samples"]) else None
                preliminary[(str(iso), point, origin)] = proposed
                acted = proposed is not None and preliminary.get((str(iso), point, origin - 1)) == proposed
                selected = best if acted else None
                target_point = proposed if acted else point
                target = shadow[target_point]
                turnover = float(selected["turnover"]) if selected else 0.0
                transition_cost = float(selected["cost"]) if selected else 0.0
                adjacent_actual_regrets = []
                for option in options:
                    target_actual = actual_cagr(future_returns, shadow[option["candidate"]], float(option["cost"]))
                    base_actual = actual_cagr(future_returns, base, 0.0)
                    adjacent_actual_regrets.append({"candidate": option["candidate"], "regret": target_actual - base_actual})
                null_pool[point].append({"iso": str(iso), "origin": origin, "adjacent_actual_regrets": adjacent_actual_regrets})
                for horizon in HORIZONS:
                    sim_h = simulations[:, :horizon, :]
                    actual_h = future_returns[:horizon]
                    base_samples = path_cagr(sim_h, base)
                    target_samples = path_cagr(sim_h, target, transition_cost)
                    regret_samples = target_samples - base_samples
                    base_actual = actual_cagr(actual_h, base, 0.0)
                    target_actual = actual_cagr(actual_h, target, transition_cost)
                    actual_regret = target_actual - base_actual
                    p05, p95 = np.quantile(regret_samples, [.05, .95])
                    records.append({
                        "iso": str(iso), "origin": origin, "decade": origin // 10 * 10,
                        "point": point, "horizon_years": horizon,
                        "acted": acted, "target_point": target_point,
                        "turnover": turnover, "transition_cost": transition_cost,
                        "forecast_mean_regret": float(regret_samples.mean()),
                        "forecast_regret_std": float(regret_samples.std(ddof=1)),
                        "actual_regret": actual_regret,
                        "crps": crps(regret_samples, actual_regret),
                        "covered_90": bool(p05 <= actual_regret <= p95),
                    })
    if not records:
        raise ValueError("no eligible adaptive-policy records")
    with CSV_OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)

    summaries: dict[str, Any] = {}
    point_passes = 0
    for point in POINTS:
        summaries[point] = {}
        for horizon in HORIZONS:
            subset = [row for row in records if row["point"] == point and row["horizon_years"] == horizon]
            active = [row for row in subset if row["acted"]]
            summary = summarize_active(subset)
            decades = defaultdict(list)
            for row in active:
                decades[int(row["decade"])].append(float(row["actual_regret"]))
            summary["positive_decade_rate"] = (
                sum(float(np.mean(values)) > 0 for values in decades.values()) / len(decades) if decades else None
            )
            summary["decade_count"] = len(decades)
            summary["concentration"] = contribution_concentration(active)
            summary["mean_turnover_on_action"] = float(np.mean([row["turnover"] for row in active])) if active else None
            summaries[point][str(horizon)] = summary
        primary = summaries[point]["3"]
        null = no_skill_null(null_pool[point], int(primary["action_count"]), point)
        primary["no_skill_null"] = null
        concentration = primary["concentration"]
        criteria = {
            "positive_mean_regret": primary["mean_regret"] is not None and primary["mean_regret"] > 0,
            "positive_decade_rate": primary["positive_decade_rate"] is not None and primary["positive_decade_rate"] >= .60,
            "crps_beats_zero": primary["mean_crps"] is not None and primary["mean_crps"] < primary["mean_zero_crps"],
            "coverage_90": primary["coverage_90"] is not None and .80 <= primary["coverage_90"] <= .98,
            "p10_regret": primary["p10_regret"] is not None and primary["p10_regret"] >= -.02,
            "beats_no_skill": primary["mean_regret"] is not None and null["median_mean_regret"] is not None and primary["mean_regret"] > null["median_mean_regret"],
            "not_concentrated": concentration["maximum_country_share"] is not None and concentration["maximum_country_share"] <= .50 and concentration["maximum_decade_share"] <= .50,
        }
        primary["admission_criteria"] = criteria
        primary["point_pass"] = all(criteria.values())
        point_passes += int(primary["point_pass"])
    disposition = "PROSPECTIVE_PAPER_CANDIDATE" if point_passes >= 4 else "RETIRED_STATIC_BAND_REBALANCING_REMAINS"
    result = {
        "schema_version": "1.0", "artifact": "v14_l4_adaptive_policy_challenger_v1",
        "status": disposition, "point_pass_count": point_passes,
        "evidence_class": "PSEUDO_OUT_OF_SAMPLE_THREE_ASSET_SHADOW_ONLY",
        "summaries": summaries, "skipped": dict(skipped),
        "eligible_country_origins": len({(row["iso"], row["origin"]) for row in records}),
        "origin_records_sha256": sha(CSV_OUT),
        "bindings": {str(path.relative_to(ROOT)): sha(path) for path in EXPECTED},
        "limitations": [
            "non_PIT_reconstructed_history", "three_asset_shadow_not_six_sleeve_fund",
            "gold_and_commodities_excluded", "linkers_merged_with_nominal_bonds",
            "country_origins_not_independent", "seven_points_not_independent",
            "provisional_cost_and_tax_conventions",
        ],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    JSON_OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    lines = [
        "# V14 L4 Adaptive Policy Challenger Result v1", "",
        f"**Disposition: `{disposition}`.** Independent review pending.", "",
        "Primary scores use only three-year action origins; abstentions cannot create perfect calibration.", "",
        "| Base point | Actions | Mean regret | Positive decades | 90% coverage | P10 regret | Beats zero CRPS | Beats no-skill | Pass |",
        "|---|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for point in POINTS:
        item = summaries[point]["3"]
        criteria = item["admission_criteria"]
        def pct(value: float | None) -> str:
            return "n/a" if value is None else f"{value:.1%}"
        lines.append(
            f"| {point} | {item['action_count']} | {pct(item['mean_regret'])} | {pct(item['positive_decade_rate'])} | "
            f"{pct(item['coverage_90'])} | {pct(item['p10_regret'])} | "
            f"{criteria['crps_beats_zero']} | {criteria['beats_no_skill']} | {item['point_pass']} |"
        )
    lines += [
        "", "## Meaning", "",
        "A pass would permit prospective paper tracking of this exact rule only. A failure retires the candidate and leaves static band rebalancing in place. This historical shadow cannot authorize a change to the actual six-sleeve portfolio.",
        "", "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]
    MEMO_OUT.write_text("\n".join(lines))
    print(json.dumps({
        "status": disposition, "point_pass_count": point_passes,
        "eligible_country_origins": result["eligible_country_origins"],
        "result_sha256": sha(JSON_OUT), "records_sha256": sha(CSV_OUT),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
