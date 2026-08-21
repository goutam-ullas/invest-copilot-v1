#!/usr/bin/env python3
"""Run the frozen F10 component-attribution diagnostic once."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
PREREG = ROOT / "docs/fund/f10-component-attribution-preregistration-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/f10-component-attribution-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/f10-component-attribution-result-v1-2026-08-21.md"
RECORDS = ROOT / "docs/fund/f10-component-attribution-origin-scores-v1-2026-08-21.csv"
MODELS = ("prior_20y", "trailing_10y", "rates_only", "equity_income_growth", "full_no_valuation", "full_structural")


def geometric(values: np.ndarray) -> float:
    return float(np.exp(np.mean(np.log1p(values))) - 1)


def crps(samples: np.ndarray, observed: float) -> float:
    x = np.sort(samples)
    n = len(x)
    spread = np.sum((2 * np.arange(1, n + 1) - n - 1) * x) / (n * n)
    return float(np.mean(np.abs(x - observed)) - spread)


def build_anchors(hist: pd.DataFrame) -> dict[str, np.ndarray]:
    returns = hist[["eq_tr", "bond_tr", "bill_rate"]].to_numpy()
    prior = np.array([geometric(returns[:, i]) for i in range(3)])
    trailing = np.array([geometric(returns[-10:, i]) for i in range(3)])
    inflation = float((hist.cpi.iloc[-1] / hist.cpi.iloc[-11]) ** 0.1 - 1)
    annual_inflation = hist.cpi.pct_change().to_numpy()[1:]
    real_equity = (1 + hist.eq_tr.to_numpy()[1:]) / (1 + annual_inflation) - 1
    real_ex_dividend = real_equity - hist.eq_div_rtn.to_numpy()[1:]
    income_growth = float(hist.eq_dp.iloc[-1] + np.median(real_ex_dividend) + inflation)
    terminal_dp = float(hist.eq_dp.median())
    valuation = math.exp(math.log(float(hist.eq_dp.iloc[-1]) / terminal_dp) / 10) - 1
    rates = prior.copy()
    rates[1:] = [float(hist.bond_rate.iloc[-1]), float(hist.bill_rate.iloc[-1])]
    equity = prior.copy()
    equity[0] = income_growth
    no_valuation = np.array([income_growth, rates[1], rates[2]])
    full = no_valuation.copy()
    full[0] += valuation
    return {
        "prior_20y": prior,
        "trailing_10y": trailing,
        "rates_only": rates,
        "equity_income_growth": equity,
        "full_no_valuation": no_valuation,
        "full_structural": full,
    }


def residual_indexes(length: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.empty((1000, 10), dtype=np.int16)
    for row in range(len(out)):
        values = []
        while len(values) < 10:
            start = int(rng.integers(0, length))
            values.extend((start + offset) % length for offset in range(3))
        out[row] = values[:10]
    return out


def simulations(hist: pd.DataFrame, anchor: np.ndarray, indexes: np.ndarray) -> np.ndarray:
    logs = np.log1p(hist[["eq_tr", "bond_tr", "bill_rate"]].to_numpy())
    residuals = logs - logs.mean(axis=0)
    return np.expm1(residuals[indexes] + np.log1p(anchor)[None, None, :])


def score(samples: np.ndarray, observed: float) -> dict[str, float]:
    return {
        "crps": crps(samples, observed),
        "absolute_error": abs(float(np.median(samples)) - observed),
        "covered_50": float(np.quantile(samples, .25) <= observed <= np.quantile(samples, .75)),
        "covered_90": float(np.quantile(samples, .05) <= observed <= np.quantile(samples, .95)),
    }


def main() -> None:
    required = ["iso", "country", "year", "cpi", "eq_tr", "eq_dp", "eq_div_rtn", "bond_tr", "bill_rate", "bond_rate"]
    frame = pd.read_stata(DATA)[required]
    points = json.loads(WEIGHTS.read_text())["points"]
    shadow = {}
    for point, item in points.items():
        w = item["weights"]
        vector = np.array([w["global_equity"], w["nominal_bonds"] + w["inflation_linked_bonds"], w["cash"]])
        shadow[point] = vector / vector.sum()

    rows, skipped = [], Counter()
    for iso, country in frame.groupby("iso", sort=True):
        country = country.sort_values("year").set_index("year")
        for origin in range(1890, 2011, 5):
            history_years = list(range(origin - 19, origin + 1))
            outcome_years = list(range(origin + 1, origin + 11))
            if not set(history_years).issubset(country.index):
                skipped["missing_history_year"] += 1
                continue
            if not set(outcome_years).issubset(country.index):
                skipped["missing_future_year"] += 1
                continue
            hist, future = country.loc[history_years], country.loc[outcome_years]
            if hist[required[3:]].isna().any().any():
                skipped["missing_history_value"] += 1
                continue
            if future[["eq_tr", "bond_tr", "bill_rate"]].isna().any().any():
                skipped["missing_future_value"] += 1
                continue
            if (hist.cpi <= 0).any() or (hist.eq_dp <= 0).any() or (hist.eq_div_rtn < 0).any() or (hist[["eq_tr", "bond_tr", "bill_rate"]] <= -1).any().any():
                skipped["invalid_domain"] += 1
                continue
            anchors = build_anchors(hist)
            indexes = residual_indexes(20, int(hashlib.sha256(f"{iso}:{origin}".encode()).hexdigest()[:16], 16))
            sims = {name: simulations(hist, anchor, indexes) for name, anchor in anchors.items()}
            actual_assets = future[["eq_tr", "bond_tr", "bill_rate"]].to_numpy()
            targets = {"equity": np.array([1., 0., 0.]), "bonds": np.array([0., 1., 0.]), "cash": np.array([0., 0., 1.]), **shadow}
            for target, weight in targets.items():
                actual = geometric(actual_assets @ weight)
                for model in MODELS:
                    sample = np.prod(1 + sims[model] @ weight, axis=1) ** .1 - 1
                    rows.append({"iso": iso, "origin": origin, "decade": origin // 10 * 10, "target": target, "model": model, "actual_cagr": actual, **score(sample, actual)})

    records = pd.DataFrame(rows)
    records.to_csv(RECORDS, index=False)
    aggregate = {}
    for target in ["equity", "bonds", "cash", *shadow]:
        subset = records[records.target == target]
        aggregate[target] = {}
        for model in MODELS:
            m = subset[subset.model == model]
            aggregate[target][model] = {"mean_crps": float(m.crps.mean()), "median_absolute_error": float(m.absolute_error.median()), "coverage_50": float(m.covered_50.mean()), "coverage_90": float(m.covered_90.mean())}

    def decade_win(target: str, challenger: str, comparator: str) -> float:
        s = records[(records.target == target) & records.model.isin([challenger, comparator])]
        table = s.groupby(["decade", "model"]).crps.mean().unstack()
        return float((table[challenger] < table[comparator]).mean())

    tests = {
        "rates_bonds": {"challenger": "rates_only", "comparator": "prior_20y", "target": "bonds"},
        "rates_cash": {"challenger": "rates_only", "comparator": "prior_20y", "target": "cash"},
        "equity_income_growth": {"challenger": "equity_income_growth", "comparator": "prior_20y", "target": "equity"},
        "valuation_normalization": {"challenger": "full_structural", "comparator": "full_no_valuation", "target": "R10"},
    }
    for item in tests.values():
        a, b, target = item["challenger"], item["comparator"], item["target"]
        item["mean_crps_improvement"] = aggregate[target][b]["mean_crps"] - aggregate[target][a]["mean_crps"]
        item["decade_win_rate"] = decade_win(target, a, b)
        item["status"] = "BROADLY_SUPPORTED" if item["mean_crps_improvement"] > 0 and item["decade_win_rate"] >= .60 else ("PROMISING_BUT_UNSTABLE" if item["mean_crps_improvement"] > 0 else "NOT_SUPPORTED")

    combined_improvements = []
    for comparator in ("prior_20y", "trailing_10y", "full_no_valuation"):
        combined_improvements.append(aggregate["R10"][comparator]["mean_crps"] - aggregate["R10"]["full_structural"]["mean_crps"])
    combined_coverage = aggregate["R10"]["full_structural"]["coverage_90"]
    combined_status = "BROADLY_SUPPORTED" if min(combined_improvements) > 0 and .80 <= combined_coverage <= .98 else ("PROMISING_BUT_UNSTABLE" if min(combined_improvements[:2]) > 0 else "NOT_SUPPORTED")
    result = {"artifact": "f10_component_attribution_result_v1", "evidence_class": "POST_F9_ATTRIBUTION_DIAGNOSTIC_NOT_CONFIRMATORY", "source_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(), "preregistration_sha256": hashlib.sha256(PREREG.read_bytes()).hexdigest(), "eligible_country_origins": int(records[["iso", "origin"]].drop_duplicates().shape[0]), "skipped_origins": dict(skipped), "aggregate": aggregate, "component_tests": tests, "combined_R10": {"status": combined_status, "crps_improvements_vs_prior_trailing_no_valuation": combined_improvements, "coverage_90": combined_coverage}, "origin_records_sha256": hashlib.sha256(RECORDS.read_bytes()).hexdigest(), "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}}
    OUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    lines = ["# F10 Component Attribution Result v1", "", "**Evidence class:** post-F9 attribution diagnostic; not confirmatory", "", "| Claim | CRPS improvement | Decade win rate | Status |", "|---|---:|---:|---|"]
    for name, item in tests.items():
        lines.append(f"| {name} | {item['mean_crps_improvement']:.4f} | {item['decade_win_rate']:.1%} | {item['status']} |")
    lines += ["", f"Combined R10 status: **{combined_status}**; 90% coverage: {combined_coverage:.1%}.", "", f"Eligible country-origins: {result['eligible_country_origins']}. Origin-level scores are retained with SHA-256 `{result['origin_records_sha256']}`.", "", "No selection, allocation, deployment, orders, or trades are authorized."]
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"result": str(OUT.relative_to(ROOT)), "statuses": {k: v["status"] for k, v in tests.items()}, "combined": combined_status}, sort_keys=True))


if __name__ == "__main__":
    main()
