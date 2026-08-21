#!/usr/bin/env python3
"""Build F11 modern joint and deep-history risk-only input panels."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
RETURNS = PRIVATE / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
HICP = PRIVATE / "inflation-vintages/stage4-netherlands-hicp-panel-export-v1.json"
JST = PRIVATE / "d4-source-data/JSTdatasetR6.dta"
MODERN = ROOT / "docs/fund/f11-modern-joint-risk-panel-v1-2026-08-21.csv"
DEEP = ROOT / "docs/fund/f11-deep-global-risk-state-panel-v1-2026-08-21.csv"
MANIFEST = ROOT / "docs/fund/f11-joint-risk-inputs-manifest-v1-2026-08-21.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sanity(frame: pd.DataFrame, columns: list[str]) -> dict[str, object]:
    result = {"rows": len(frame), "first": str(frame.iloc[0, 0]), "last": str(frame.iloc[-1, 0])}
    result["columns"] = {}
    for column in columns:
        series = frame[column].dropna()
        result["columns"][column] = {
            "missing": int(frame[column].isna().sum()),
            "minimum": float(series.min()),
            "maximum": float(series.max()),
            "negative": int((series < 0).sum()),
            "zero": int((series == 0).sum()),
            "positive": int((series > 0).sum()),
        }
    return result


def build_modern() -> pd.DataFrame:
    returns = pd.read_csv(RETURNS)
    hicp_raw = json.loads(HICP.read_text())
    hicp_rows = []
    for item in hicp_raw["observations"]:
        hicp_rows.append({
            "month": item["observation_month"],
            "hicp_first_release_level": item["first_release"]["value"],
            "hicp_first_release_published_at": item["first_release"]["published_at"],
            "hicp_revised_level": item["revised"]["value"],
            "hicp_revised_published_at": item["revised"]["published_at"],
        })
    hicp = pd.DataFrame(hicp_rows).sort_values("month")
    hicp["inflation_first_release_monthly"] = hicp.hicp_first_release_level.pct_change()
    hicp["inflation_revised_monthly"] = hicp.hicp_revised_level.pct_change()
    merged = returns.merge(hicp, on="month", how="inner").sort_values("month")
    merged = merged.dropna(subset=["inflation_first_release_monthly", "inflation_revised_monthly"])
    return merged


def build_deep() -> pd.DataFrame:
    raw = pd.read_stata(JST)[["iso", "year", "cpi", "eq_tr", "bond_tr", "bill_rate"]]
    raw = raw.sort_values(["iso", "year"])
    raw["inflation"] = raw.groupby("iso").cpi.pct_change(fill_method=None)
    complete = raw.dropna(subset=["inflation", "eq_tr", "bond_tr", "bill_rate"])
    complete = complete[(complete[["eq_tr", "bond_tr", "bill_rate", "inflation"]] > -1).all(axis=1)]
    complete["real_equity_return"] = (1 + complete.eq_tr) / (1 + complete.inflation) - 1
    complete["real_bond_return"] = (1 + complete.bond_tr) / (1 + complete.inflation) - 1
    complete["real_bill_return"] = (1 + complete.bill_rate) / (1 + complete.inflation) - 1
    annual = complete.groupby("year").agg(
        country_count=("iso", "nunique"),
        global_real_equity_return=("real_equity_return", "mean"),
        global_real_bond_return=("real_bond_return", "mean"),
        global_real_bill_return=("real_bill_return", "mean"),
        equal_country_mean_inflation=("inflation", "mean"),
        median_country_inflation=("inflation", "median"),
    ).reset_index()
    annual = annual[annual.country_count >= 5].copy()
    annual["stock_bond_correlation_10y"] = annual.global_real_equity_return.rolling(10).corr(annual.global_real_bond_return)
    annual["equity_volatility_10y"] = annual.global_real_equity_return.rolling(10).std(ddof=1)
    annual["bond_volatility_10y"] = annual.global_real_bond_return.rolling(10).std(ddof=1)
    annual["positive_stock_bond_correlation"] = np.where(
        annual.stock_bond_correlation_10y.isna(), "UNCLASSIFIED",
        np.where(annual.stock_bond_correlation_10y > 0, "POSITIVE", "NON_POSITIVE"),
    )
    return annual


def main() -> None:
    modern, deep = build_modern(), build_deep()
    modern.to_csv(MODERN, index=False)
    deep.to_csv(DEEP, index=False)
    return_columns = [column for column in modern if column.startswith("return_")]
    manifest = {
        "artifact": "f11_joint_risk_inputs_manifest_v1",
        "source_sha256": {"exact_returns": sha(RETURNS), "nl_hicp": sha(HICP), "jst": sha(JST)},
        "outputs": {"modern": {"path": str(MODERN.relative_to(ROOT)), "sha256": sha(MODERN)}, "deep": {"path": str(DEEP.relative_to(ROOT)), "sha256": sha(DEEP)}},
        "modern": sanity(modern, return_columns + ["inflation_first_release_monthly", "inflation_revised_monthly"]),
        "deep": sanity(deep, ["global_real_equity_return", "global_real_bond_return", "global_real_bill_return", "equal_country_mean_inflation", "median_country_inflation", "stock_bond_correlation_10y", "equity_volatility_10y"]),
        "conventions": {
            "modern_returns": "monthly_EUR_nominal_total_return_proxies",
            "modern_inflation": "Netherlands_HICP_monthly_change_first_release_and_revised",
            "deep_returns": "annual_equal_country_real_total_return_risk_only",
            "deep_inflation": "annual_equal_country_mean_and_median_local_CPI_change_reported_separately",
            "cross_source_return_level_combination": False,
        },
        "limitations": ["modern_joint_span_begins_2015_12", "deep_panel_not_EUR_and_not_instrument_exact", "equal_country_deep_series_is_risk_state_not_return_anchor"],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    MANIFEST.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n")
    print(json.dumps({"modern_rows": len(modern), "deep_rows": len(deep), "manifest_sha256": sha(MANIFEST)}, sort_keys=True))


if __name__ == "__main__":
    main()
