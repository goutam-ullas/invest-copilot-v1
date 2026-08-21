#!/usr/bin/env python3
"""Run the preregistered F9 century-scale future-blind falsification."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
WEIGHTS = ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json"
OUT_JSON = ROOT / "docs/fund/f9-historical-future-blind-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/f9-historical-future-blind-result-v1-2026-08-21.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def geometric(values: np.ndarray) -> float:
    return float(np.exp(np.mean(np.log1p(values))) - 1)


def crps(samples: np.ndarray, observed: float) -> float:
    x = np.sort(samples)
    n = len(x)
    pair = 2.0 * np.sum((2 * np.arange(1, n + 1) - n - 1) * x) / (n * n)
    return float(np.mean(np.abs(x - observed)) - 0.5 * pair)


def anchors(hist: pd.DataFrame) -> dict[str, np.ndarray]:
    inflation = hist.cpi.iloc[-1] / hist.cpi.iloc[-11]
    inflation = float(inflation ** (1 / 10) - 1)
    annual_inflation = hist.cpi.pct_change().to_numpy()[1:]
    real_eq = (1 + hist.eq_tr.to_numpy()[1:]) / (1 + annual_inflation) - 1
    ex_div = real_eq - hist.eq_dp.to_numpy()[1:]
    current_dp = float(hist.eq_dp.iloc[-1])
    terminal_dp = float(hist.eq_dp.median())
    valuation = math.exp(math.log(current_dp / terminal_dp) / 10) - 1
    structural = np.array([
        current_dp + float(np.median(ex_div)) + inflation + valuation,
        float(hist.bond_rate.iloc[-1]),
        float(hist.bill_rate.iloc[-1]),
    ])
    returns = hist[["eq_tr", "bond_tr", "bill_rate"]].to_numpy()
    return {
        "structural": structural,
        "trailing_10y": np.array([geometric(returns[-10:, i]) for i in range(3)]),
        "prior_20y": np.array([geometric(returns[:, i]) for i in range(3)]),
    }


def paths(hist: pd.DataFrame, anchor: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    r = hist[["eq_tr", "bond_tr", "bill_rate"]].to_numpy()
    logs = np.log1p(r)
    residual = logs - logs.mean(axis=0)
    out = np.empty((2000, 10, 3))
    for i in range(2000):
        seq = []
        while len(seq) < 10:
            start = int(rng.integers(0, len(residual)))
            seq.extend(residual[(start + j) % len(residual)] for j in range(3))
        out[i] = np.expm1(np.asarray(seq[:10]) + np.log1p(anchor))
    return out


def cagr(portfolio_returns: np.ndarray) -> np.ndarray:
    return np.prod(1 + portfolio_returns, axis=-1) ** 0.1 - 1


def main() -> None:
    raw = pd.read_stata(DATA)
    cols = ["iso", "country", "year", "cpi", "eq_tr", "eq_dp", "bond_tr", "bill_rate", "bond_rate"]
    frame = raw[cols].copy()
    points = json.loads(WEIGHTS.read_text())["points"]
    shadow = {}
    for point, item in points.items():
        w = item["weights"]
        v = np.array([w["global_equity"], w["nominal_bonds"] + w["inflation_linked_bonds"], w["cash"]])
        shadow[point] = v / v.sum()

    records = []
    for iso, country in frame.groupby("iso", sort=True):
        country = country.sort_values("year").set_index("year")
        for year in range(1890, 2011, 5):
            years = list(range(year - 19, year + 1))
            future_years = list(range(year + 1, year + 11))
            if not set(years + future_years).issubset(country.index):
                continue
            hist = country.loc[years]
            future = country.loc[future_years]
            if hist[cols[3:]].isna().any().any() or future[["eq_tr", "bond_tr", "bill_rate"]].isna().any().any():
                continue
            if (hist.cpi <= 0).any() or (hist.eq_dp <= 0).any() or (hist[["eq_tr", "bond_tr", "bill_rate"]] <= -1).any().any():
                continue
            a = anchors(hist)
            actual_assets = future[["eq_tr", "bond_tr", "bill_rate"]].to_numpy()
            rng = np.random.default_rng(int(hashlib.sha256(f"{iso}:{year}".encode()).hexdigest()[:16], 16))
            sims = {name: paths(hist, value, rng) for name, value in a.items()}
            for point, weight in shadow.items():
                actual = geometric(actual_assets @ weight)
                row = {"iso": iso, "origin": year, "decade": (year // 10) * 10, "point": point, "actual_cagr": actual}
                for name, sim in sims.items():
                    forecast = cagr(sim @ weight)
                    row[f"{name}_median"] = float(np.median(forecast))
                    row[f"{name}_crps"] = crps(forecast, actual)
                    row[f"{name}_abs_error"] = abs(row[f"{name}_median"] - actual)
                    row[f"{name}_p05"] = float(np.quantile(forecast, 0.05))
                    row[f"{name}_p25"] = float(np.quantile(forecast, 0.25))
                    row[f"{name}_p75"] = float(np.quantile(forecast, 0.75))
                    row[f"{name}_p95"] = float(np.quantile(forecast, 0.95))
                records.append(row)

    result_frame = pd.DataFrame(records)
    summaries = {}
    for label, subset in {"all_countries": result_frame, "excluding_DEU_JPN": result_frame[~result_frame.iso.isin(["DEU", "JPN"])]}.items():
        models = {}
        for name in ["structural", "trailing_10y", "prior_20y"]:
            models[name] = {
                "mean_crps": float(subset[f"{name}_crps"].mean()),
                "median_absolute_error": float(subset[f"{name}_abs_error"].median()),
                "coverage_50": float(((subset.actual_cagr >= subset[f"{name}_p25"]) & (subset.actual_cagr <= subset[f"{name}_p75"])).mean()),
                "coverage_90": float(((subset.actual_cagr >= subset[f"{name}_p05"]) & (subset.actual_cagr <= subset[f"{name}_p95"])).mean()),
            }
        decade = subset.groupby("decade")[["structural_crps", "trailing_10y_crps", "prior_20y_crps"]].mean()
        decade_win = ((decade.structural_crps < decade.trailing_10y_crps) & (decade.structural_crps < decade.prior_20y_crps)).mean()
        summaries[label] = {"rows": len(subset), "origins": int(subset[["iso", "origin"]].drop_duplicates().shape[0]), "decades": len(decade), "structural_beats_both_nulls_decade_rate": float(decade_win), "models": models}

    primary = summaries["all_countries"]
    sm = primary["models"]["structural"]
    beats = sm["mean_crps"] < primary["models"]["trailing_10y"]["mean_crps"] and sm["mean_crps"] < primary["models"]["prior_20y"]["mean_crps"]
    coverage_ok = 0.80 <= sm["coverage_90"] <= 0.98
    verdict = "SUPPORTED" if beats and primary["structural_beats_both_nulls_decade_rate"] >= 0.60 and coverage_ok else ("MIXED" if beats else "NOT_SUPPORTED")
    sanity = {}
    for col in cols[3:]:
        s = frame[col].dropna()
        sanity[col] = {"first": float(s.iloc[0]), "last": float(s.iloc[-1]), "min": float(s.min()), "max": float(s.max()), "missing": int(frame[col].isna().sum()), "negative": int((s < 0).sum()), "zero": int((s == 0).sum()), "positive": int((s > 0).sum())}
    payload = {
        "artifact": "f9_historical_future_blind_result_v1",
        "verdict": verdict,
        "evidence_class": "PSEUDO_OUT_OF_SAMPLE_NON_VINTAGE_DISCOVERY_STRESS_GRADE",
        "limitations": ["three_asset_shadow_only", "method_designed_with_knowledge_of_history", "country_local_not_global_portfolio", "no_gold_commodities_linkers_currency_tax_cost_or_ETF_tracking"],
        "source_sha256": sha(DATA),
        "preregistration_sha256": sha(ROOT / "docs/fund/f9-historical-future-blind-preregistration-v1-2026-08-21.md"),
        "shadow_weights": {k: dict(zip(["equity", "bonds", "cash"], map(float, v))) for k, v in shadow.items()},
        "content_sanity": sanity,
        "summaries": summaries,
        "authority": {"allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT_JSON.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    lines = ["# F9 Historical Future-Blind Result v1", "", f"**Verdict: {verdict}.**", "", "This is a future-blind calculation on reconstructed history, not a vintage-perfect backtest and not evidence of live skill.", "", "## Primary scores", "", "| Model | Mean CRPS | Median absolute error | 90% coverage |", "|---|---:|---:|---:|"]
    for name, item in primary["models"].items():
        lines.append(f"| {name} | {item['mean_crps']:.4f} | {item['median_absolute_error']:.2%} | {item['coverage_90']:.1%} |")
    lines += ["", f"Eligible country-origins: {primary['origins']}; calendar decades: {primary['decades']}; structural model beat both nulls in {primary['structural_beats_both_nulls_decade_rate']:.1%} of decade clusters.", "", "## Interpretation", "", "The result tests a three-asset shadow of the structural method. It does not validate the full six-sleeve frontier. The Germany/Japan exclusion is retained in the JSON as a predeclared sensitivity.", "", "No selection, allocation, deployment, orders, or trades are authorized."]
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"verdict": verdict, "origins": primary["origins"], "decades": primary["decades"], "json_sha256": sha(OUT_JSON), "md_sha256": sha(OUT_MD)}, sort_keys=True))


if __name__ == "__main__":
    main()
