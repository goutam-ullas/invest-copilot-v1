#!/usr/bin/env python3
"""Run the frozen F12 global-equity anchor attribution tournament."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d4-source-data/JSTdatasetR6.dta"
PREREG = ROOT / "docs/fund/f12-global-equity-anchor-preregistration-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/f12-global-equity-anchor-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/f12-global-equity-anchor-result-v1-2026-08-21.md"
RECORDS = ROOT / "docs/fund/f12-global-equity-anchor-origin-records-v1-2026-08-21.csv"
CANDIDATES = ("trailing_10y", "prior_20y", "expanding_history", "shrinkage_50", "income_growth", "real_bond_plus_erp", "equal_ensemble")


def geometric(values: np.ndarray) -> float:
    return float(np.exp(np.mean(np.log1p(values))) - 1)


def era(origin: int) -> str:
    if origin <= 1935:
        return "pre_1945"
    if origin <= 1975:
        return "postwar_repression"
    if origin <= 2000:
        return "disinflation"
    return "modern_short"


def build_country_panel() -> pd.DataFrame:
    columns = ["iso", "year", "cpi", "eq_tr", "bond_tr", "bond_rate", "eq_dp", "eq_div_rtn"]
    frame = pd.read_stata(DATA)[columns].sort_values(["iso", "year"])
    frame["inflation"] = frame.groupby("iso").cpi.pct_change(fill_method=None)
    frame["inflation_10y"] = frame.groupby("iso").cpi.pct_change(10, fill_method=None).add(1).pow(.1).sub(1)
    frame["real_equity"] = (1 + frame.eq_tr) / (1 + frame.inflation) - 1
    frame["real_bond"] = (1 + frame.bond_tr) / (1 + frame.inflation) - 1
    frame["real_bond_yield"] = frame.bond_rate - frame.inflation_10y
    frame["real_ex_dividend"] = frame.real_equity - frame.eq_div_rtn
    return frame


def build_global(frame: pd.DataFrame) -> pd.DataFrame:
    complete = frame.dropna(subset=["real_equity", "real_bond", "eq_dp", "real_ex_dividend", "real_bond_yield"])
    global_frame = complete.groupby("year").agg(
        country_count=("iso", "nunique"),
        real_equity=("real_equity", "mean"),
        real_bond=("real_bond", "mean"),
        dividend_yield=("eq_dp", "mean"),
        real_ex_dividend=("real_ex_dividend", "median"),
        real_bond_yield=("real_bond_yield", "median"),
    )
    return global_frame[global_frame.country_count >= 5]


def forecasts(hist: pd.DataFrame) -> dict[str, float]:
    equity = hist.real_equity.to_numpy()
    trailing = geometric(equity[-10:])
    prior = geometric(equity[-20:])
    expanding = geometric(equity)
    shrinkage = math.expm1((math.log1p(prior) + math.log1p(expanding)) / 2)
    income = float(hist.dividend_yield.iloc[-1] + hist.real_ex_dividend.iloc[-20:].median())
    erp = float((hist.real_equity - hist.real_bond).median())
    bond_erp = float(hist.real_bond_yield.iloc[-1] + erp)
    ensemble = (shrinkage + income + bond_erp) / 3
    return {"trailing_10y": trailing, "prior_20y": prior, "expanding_history": expanding, "shrinkage_50": shrinkage, "income_growth": income, "real_bond_plus_erp": bond_erp, "equal_ensemble": ensemble}


def main() -> None:
    country = build_country_panel()
    global_frame = build_global(country)
    rows = []
    for origin in range(1900, 2011, 5):
        history = global_frame.loc[global_frame.index <= origin]
        future_years = list(range(origin + 1, origin + 11))
        if len(history) < 20 or not set(future_years).issubset(global_frame.index):
            continue
        actual = geometric(global_frame.loc[future_years, "real_equity"].to_numpy())
        for candidate, forecast in forecasts(history).items():
            error = forecast - actual
            rows.append({"origin": origin, "decade": origin // 10 * 10, "era": era(origin), "candidate": candidate, "forecast_real_return": forecast, "actual_10y_real_cagr": actual, "error": error, "absolute_error": abs(error), "squared_error": error * error})
    records = pd.DataFrame(rows)
    records.to_csv(RECORDS, index=False)
    summary = {}
    for candidate in CANDIDATES:
        item = records[records.candidate == candidate]
        by_era = item.groupby("era").absolute_error.mean().to_dict()
        summary[candidate] = {"median_absolute_error": float(item.absolute_error.median()), "mean_absolute_error": float(item.absolute_error.mean()), "bias": float(item.error.mean()), "rmse": float(np.sqrt(item.squared_error.mean())), "era_mae": {k: float(v) for k, v in by_era.items()}}
    pivot = records.pivot_table(index=["origin", "decade"], columns="candidate", values="absolute_error")
    prior_decades = pivot.groupby("decade").mean()
    base = summary["prior_20y"]
    trailing = summary["trailing_10y"]
    for candidate in CANDIDATES:
        decade_win = float((prior_decades[candidate] < prior_decades.prior_20y).mean()) if candidate != "prior_20y" else 0.0
        era_ratios = {name: value / base["era_mae"][name] for name, value in summary[candidate]["era_mae"].items()}
        beats_both = summary[candidate]["median_absolute_error"] < min(base["median_absolute_error"], trailing["median_absolute_error"]) and summary[candidate]["mean_absolute_error"] < min(base["mean_absolute_error"], trailing["mean_absolute_error"])
        stable = decade_win >= .60 and max(era_ratios.values()) <= 1.20
        status = "RETAIN_FOR_PROSPECTIVE" if beats_both and stable else ("PROMISING_BUT_UNSTABLE" if beats_both else "NOT_SUPPORTED")
        summary[candidate].update({"decade_win_rate_vs_prior_20y": decade_win, "era_mae_ratio_vs_prior_20y": era_ratios, "status": status})
    retained = [name for name, item in summary.items() if item["status"] == "RETAIN_FOR_PROSPECTIVE"]
    result = {"artifact": "f12_global_equity_anchor_result_v1", "evidence_class": "POST_F9_FUTURE_BLIND_RECONSTRUCTED_DIAGNOSTIC", "origins": int(records.origin.nunique()), "first_origin": int(records.origin.min()), "last_origin": int(records.origin.max()), "summary": summary, "retained_for_prospective": retained, "source_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(), "preregistration_sha256": hashlib.sha256(PREREG.read_bytes()).hexdigest(), "origin_records_sha256": hashlib.sha256(RECORDS.read_bytes()).hexdigest(), "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}}
    OUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    lines = ["# F12 Global Equity Anchor Result v1", "", "| Candidate | Median abs. error | Mean abs. error | Bias | Decade win | Status |", "|---|---:|---:|---:|---:|---|"]
    for candidate in CANDIDATES:
        item = summary[candidate]
        lines.append(f"| {candidate} | {item['median_absolute_error']:.2%} | {item['mean_absolute_error']:.2%} | {item['bias']:.2%} | {item['decade_win_rate_vs_prior_20y']:.1%} | {item['status']} |")
    lines += ["", f"Retained for prospective evaluation: {', '.join(retained) if retained else 'none'}.", "", "This is reconstructed diagnostic evidence, not live predictive admission. No selection, allocation, deployment, orders, or trades are authorized."]
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(json.dumps({"origins": result["origins"], "retained": retained, "result_sha256": hashlib.sha256(OUT.read_bytes()).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()
