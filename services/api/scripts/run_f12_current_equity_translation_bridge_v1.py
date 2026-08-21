#!/usr/bin/env python3
"""Build the bounded F12 current EUR-real equity translation sensitivity."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np
import pandas as pd
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.db import get_engine  # noqa: E402

OWNER_ROOT = API / ".fund-account-truth/pilot_project_owner_personal_fund"
FX_PATH = OWNER_ROOT / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
SPYI_PATH = OWNER_ROOT / "issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv"
JST_PATH = OWNER_ROOT / "d4-source-data/JSTdatasetR6.dta"
PREREG = ROOT / "docs/fund/f12-current-equity-translation-bridge-preregistration-v1-2026-08-21.md"
OUT = ROOT / "docs/fund/f12-current-equity-translation-bridge-result-v1-2026-08-21.json"
OUT_MD = ROOT / "docs/fund/f12-current-equity-translation-bridge-result-v1-2026-08-21.md"
PRIVATE_EXTRACT = OWNER_ROOT / "f12-current-equity-translation-bridge-v1/source-extract.csv"
PRIVATE_HICP_EXTRACT = OWNER_ROOT / "f12-current-equity-translation-bridge-v1/hicp-extract.csv"

START_LEVEL_MONTH = "2006-07"
END_LEVEL_MONTH = "2026-07"
WEIGHTS = {"SPY": 0.55, "EFA": 0.35, "EEM": 0.10}
MARKET_SQL = """
WITH raw AS (
  SELECT UPPER(symbol) AS symbol, (ts AT TIME ZONE 'UTC')::date AS observed_date,
         close_tr, LOWER(source) AS source
  FROM market_price_daily
  WHERE LOWER(source) = 'yfinance'
    AND LOWER(region) = 'us'
    AND UPPER(symbol) IN ('SPY','EFA','EEM')
    AND close_tr IS NOT NULL
    AND (ts AT TIME ZONE 'UTC')::date BETWEEN DATE '2006-07-01' AND DATE '2026-07-31'
)
SELECT symbol, observed_date, MIN(close_tr)::text AS close_tr, MIN(source) AS source,
       COUNT(*) AS source_row_count, COUNT(DISTINCT close_tr) AS distinct_value_count
FROM raw
GROUP BY symbol, observed_date
ORDER BY symbol, observed_date
""".strip()
HICP_SQL = """
SELECT observation_date, value::text AS value, revision_id, retrieved_at, source_payload_hash
FROM fund_macro_source_vintages
WHERE research_profile_id = 'account_independent_v1'
  AND source_id = 'ecb_data_portal'
  AND series_id = 'HICP.M.NL.N.000000.4D0.INX'
  AND observation_date BETWEEN '2006-07-01' AND '2026-07-01'
ORDER BY observation_date
""".strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def month_range(start: str, end: str) -> list[str]:
    current = pd.Period(start, freq="M")
    terminal = pd.Period(end, freq="M")
    result = []
    while current <= terminal:
        result.append(str(current))
        current += 1
    return result


def latest_common_monthly_levels(
    market_rows: Iterable[Mapping[str, object]], fx_rows: Iterable[Mapping[str, object]]
) -> tuple[dict[str, dict[str, float]], dict[str, float], dict[str, str]]:
    prices: dict[str, dict[date, float]] = defaultdict(dict)
    for row in market_rows:
        symbol = str(row["symbol"]).upper()
        observed = date.fromisoformat(str(row["observed_date"])[:10])
        value = float(row["close_tr"])
        exact_duplicates = int(row.get("distinct_value_count", 1)) == 1
        if symbol not in WEIGHTS or observed in prices[symbol] or not exact_duplicates or not math.isfinite(value) or value <= 0:
            raise ValueError("market rows violate identity, uniqueness, or positivity")
        prices[symbol][observed] = value
    fx = {}
    for row in fx_rows:
        observed = date.fromisoformat(str(row["date"])[:10])
        value = float(row["value"])
        if observed in fx or not math.isfinite(value) or value <= 0:
            raise ValueError("FX rows violate uniqueness or positivity")
        fx[observed] = value
    common = set(fx)
    for symbol in WEIGHTS:
        common &= set(prices[symbol])
    monthly_dates: dict[str, date] = {}
    for observed in sorted(common):
        monthly_dates[observed.strftime("%Y-%m")] = observed
    required = month_range(START_LEVEL_MONTH, END_LEVEL_MONTH)
    if [month for month in required if month not in monthly_dates]:
        raise ValueError("required monthly market/FX overlap is incomplete")
    levels = {
        month: {symbol: prices[symbol][monthly_dates[month]] / fx[monthly_dates[month]] for symbol in WEIGHTS}
        for month in required
    }
    fx_levels = {month: fx[monthly_dates[month]] for month in required}
    source_dates = {month: monthly_dates[month].isoformat() for month in required}
    return levels, fx_levels, source_dates


def monthly_proxy_returns(levels: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    months = sorted(levels)
    return {
        current: sum(WEIGHTS[symbol] * (levels[current][symbol] / levels[previous][symbol] - 1) for symbol in WEIGHTS)
        for previous, current in zip(months, months[1:])
    }


def monthly_index_returns(rows: Iterable[Mapping[str, object]]) -> tuple[dict[str, float], dict[str, float]]:
    levels = {}
    for row in rows:
        month = str(row["observation_date"])[:7]
        value = float(row["value"])
        if month in levels or not math.isfinite(value) or value <= 0:
            raise ValueError("HICP rows violate monthly uniqueness or positivity")
        levels[month] = value
    required = month_range(START_LEVEL_MONTH, END_LEVEL_MONTH)
    if list(sorted(levels)) != required:
        raise ValueError("HICP month universe differs")
    returns = {current: levels[current] / levels[previous] - 1 for previous, current in zip(required, required[1:])}
    return levels, returns


def annualized(values: Iterable[float]) -> float:
    data = list(values)
    return math.prod(1 + value for value in data) ** (12 / len(data)) - 1


def expanding_reference() -> float:
    frame = pd.read_stata(JST_PATH)[["iso", "year", "cpi", "eq_tr", "bond_tr", "bond_rate", "eq_dp", "eq_div_rtn"]].sort_values(["iso", "year"])
    frame["inflation"] = frame.groupby("iso").cpi.pct_change(fill_method=None)
    frame["inflation_10y"] = frame.groupby("iso").cpi.pct_change(10, fill_method=None).add(1).pow(.1).sub(1)
    frame["real_equity"] = (1 + frame.eq_tr) / (1 + frame.inflation) - 1
    frame["real_bond"] = (1 + frame.bond_tr) / (1 + frame.inflation) - 1
    frame["real_bond_yield"] = frame.bond_rate - frame.inflation_10y
    frame["real_ex_dividend"] = frame.real_equity - frame.eq_div_rtn
    complete = frame.dropna(subset=["real_equity", "real_bond", "eq_dp", "real_ex_dividend", "real_bond_yield"])
    global_returns = complete.groupby("year").agg(country_count=("iso", "nunique"), real_equity=("real_equity", "mean"))
    values = global_returns[(global_returns.country_count >= 5) & (global_returns.index <= 2020)].real_equity.to_numpy()
    return float(np.exp(np.mean(np.log1p(values))) - 1)


def exact_date_overlap_returns(
    market_rows: Iterable[Mapping[str, object]],
    nav_rows: Iterable[Mapping[str, object]],
    fx_rows: Iterable[Mapping[str, object]],
) -> tuple[list[float], list[float], dict[str, float], dict[str, str]]:
    prices: dict[str, dict[date, float]] = defaultdict(dict)
    for row in market_rows:
        symbol = str(row["symbol"]).upper()
        observed = date.fromisoformat(str(row["observed_date"])[:10])
        value = float(row["close_tr"])
        if symbol not in WEIGHTS or observed in prices[symbol] or int(row.get("distinct_value_count", 1)) != 1 or not math.isfinite(value) or value <= 0:
            raise ValueError("overlap market rows violate identity, uniqueness, or positivity")
        prices[symbol][observed] = value
    nav = {}
    for row in nav_rows:
        observed = date.fromisoformat(str(row["date"])[:10])
        value = float(row["value"])
        if observed in nav or not math.isfinite(value) or value <= 0:
            raise ValueError("SPYI NAV rows violate uniqueness or positivity")
        nav[observed] = value
    fx = {}
    for row in fx_rows:
        observed = date.fromisoformat(str(row["date"])[:10])
        value = float(row["value"])
        if observed in fx or not math.isfinite(value) or value <= 0:
            raise ValueError("overlap FX rows violate uniqueness or positivity")
        fx[observed] = value
    common = set(nav) & set(fx)
    for symbol in WEIGHTS:
        common &= set(prices[symbol])
    monthly_dates = {}
    for observed in sorted(common):
        month = observed.strftime("%Y-%m")
        if "2011-06" <= month <= END_LEVEL_MONTH:
            monthly_dates[month] = observed
    expected = month_range("2011-06", END_LEVEL_MONTH)
    if sorted(monthly_dates) != expected:
        raise ValueError("exact-date SPYI overlap is not continuous")
    proxy_levels = {
        month: {symbol: prices[symbol][observed] / fx[observed] for symbol in WEIGHTS}
        for month, observed in monthly_dates.items()
    }
    nav_levels = {month: nav[observed] / fx[observed] for month, observed in monthly_dates.items()}
    proxy_returns = monthly_proxy_returns(proxy_levels)
    proxy_values = [proxy_returns[month] for month in expected[1:]]
    nav_values = [nav_levels[current] / nav_levels[previous] - 1 for previous, current in zip(expected, expected[1:])]
    return proxy_values, nav_values, nav_levels, {month: monthly_dates[month].isoformat() for month in expected}


def sign_counts(values: Iterable[float]) -> dict[str, int]:
    data = list(values)
    return {"negative": sum(value < 0 for value in data), "zero": sum(value == 0 for value in data), "positive": sum(value > 0 for value in data)}


def numeric_summary(values: Iterable[float]) -> dict[str, object]:
    data = list(values)
    return {"minimum": min(data), "maximum": max(data), "sign_counts": sign_counts(data), "missing_count": 0}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    if not os.getenv("NEON_CONN_STR") and not os.getenv("DATABASE_URL"):
        from dotenv import load_dotenv
        load_dotenv(ROOT / "services/.env")
    with get_engine().connect() as connection:
        market = [dict(row._mapping) for row in connection.execute(text(MARKET_SQL))]
        hicp = [dict(row._mapping) for row in connection.execute(text(HICP_SQL))]
    fx = load_csv(FX_PATH)
    nav = load_csv(SPYI_PATH)
    PRIVATE_EXTRACT.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fields = ("symbol", "observed_date", "close_tr", "source", "source_row_count", "distinct_value_count")
    with PRIVATE_EXTRACT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: row.get(key, 1) for key in fields} for row in market)
    hicp_fields = ("observation_date", "value", "revision_id", "retrieved_at", "source_payload_hash")
    with PRIVATE_HICP_EXTRACT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=hicp_fields)
        writer.writeheader()
        writer.writerows({key: row[key] for key in hicp_fields} for row in hicp)

    # All calculations consume the just-sealed extracts rather than mutable query objects.
    market = load_csv(PRIVATE_EXTRACT)
    hicp = load_csv(PRIVATE_HICP_EXTRACT)
    levels, fx_levels, dates = latest_common_monthly_levels(market, fx)
    proxy = monthly_proxy_returns(levels)
    hicp_levels, inflation = monthly_index_returns(hicp)
    real = {month: (1 + proxy[month]) / (1 + inflation[month]) - 1 for month in proxy}
    proxy_overlap, nav_overlap, nav_levels, overlap_dates = exact_date_overlap_returns(market, nav, fx)
    differences = np.asarray(proxy_overlap) - np.asarray(nav_overlap)
    correlation = float(np.corrcoef(proxy_overlap, nav_overlap)[0, 1])
    tracking_error = float(np.std(differences, ddof=1) * math.sqrt(12))
    expanding = expanding_reference()
    recent_real = annualized(real.values())
    shrinkage = math.expm1((math.log1p(expanding) + math.log1p(recent_real)) / 2)

    usable = len(proxy) == 240 and len(proxy_overlap) >= 120 and correlation >= 0.90 and tracking_error <= 0.05
    first_months = month_range(START_LEVEL_MONTH, END_LEVEL_MONTH)[:3]
    last_months = month_range(START_LEVEL_MONTH, END_LEVEL_MONTH)[-3:]
    result = {
        "artifact": "f12_current_equity_translation_bridge_result_v1",
        "status": "USABLE_AS_TRANSLATION_SENSITIVITY" if usable else "RETIRED_TRANSLATION_BRIDGE",
        "convention": {
            "proxy": "monthly_rebalanced_55pct_SPY_35pct_EFA_10pct_EEM_total_return_levels",
            "currency": "EUR_via_USD_per_EUR_DEXUSEU",
            "inflation": "current_revised_Netherlands_HICP_all_items_non_PIT",
            "instrument_mapping": "SPYI_sensitivity_not_exact_instrument_history",
            "fees": "embedded_in_each_observed_fund_series_no_extra_TER_subtraction",
        },
        "coverage": {"level_months": len(levels), "return_months": len(proxy), "first_level_month": min(levels), "last_level_month": max(levels), "overlap_return_months": len(proxy_overlap)},
        "translated_anchors": {
            "historical_local_real_static_reference": expanding,
            "modern_20y_proxy_EUR_Netherlands_real_cagr": recent_real,
            "cross_convention_shrinkage_sensitivity_prohibited_from_forward_use": shrinkage,
        },
        "overlap_diagnostic": {
            "proxy_nominal_EUR_cagr": annualized(proxy_overlap),
            "SPYI_official_NAV_nominal_EUR_cagr": annualized(nav_overlap),
            "relative_annualized_difference": (1 + annualized(proxy_overlap)) / (1 + annualized(nav_overlap)) - 1,
            "monthly_return_correlation": correlation,
            "annualized_tracking_error": tracking_error,
            "endpoint_rule": "one_exact_date_common_to_SPY_EFA_EEM_SPYI_and_DEXUSEU_per_month",
        },
        "content_sanity": {
            "market_EUR_levels_first": [{"month": month, "date": dates[month], **levels[month]} for month in first_months],
            "market_EUR_levels_last": [{"month": month, "date": dates[month], **levels[month]} for month in last_months],
            "FX_first": [{"month": month, "USD_per_EUR": fx_levels[month]} for month in first_months],
            "FX_last": [{"month": month, "USD_per_EUR": fx_levels[month]} for month in last_months],
            "HICP_first": [{"month": month, "index": hicp_levels[month]} for month in first_months],
            "HICP_last": [{"month": month, "index": hicp_levels[month]} for month in last_months],
            "SPYI_NAV_EUR_first": [{"month": month, "level": nav_levels[month]} for month in sorted(nav_levels)[:3]],
            "SPYI_NAV_EUR_last": [{"month": month, "level": nav_levels[month]} for month in sorted(nav_levels)[-3:]],
            "SPYI_overlap_dates_first": [{"month": month, "date": overlap_dates[month]} for month in sorted(overlap_dates)[:3]],
            "SPYI_overlap_dates_last": [{"month": month, "date": overlap_dates[month]} for month in sorted(overlap_dates)[-3:]],
            "market_EUR_level_summaries": {symbol: numeric_summary(levels[month][symbol] for month in levels) for symbol in WEIGHTS},
            "FX_summary": numeric_summary(fx_levels.values()),
            "HICP_summary": numeric_summary(hicp_levels.values()),
            "SPYI_NAV_EUR_summary": numeric_summary(nav_levels.values()),
            "market_duplicate_handling": {
                "exact_duplicate_dates_collapsed": sum(int(row["source_row_count"]) > 1 for row in market),
                "maximum_source_rows_per_symbol_date": max(int(row["source_row_count"]) for row in market),
                "conflicting_value_dates": sum(int(row["distinct_value_count"]) != 1 for row in market),
            },
            "proxy_return_min": min(proxy.values()), "proxy_return_max": max(proxy.values()), "proxy_return_signs": sign_counts(proxy.values()),
            "real_return_min": min(real.values()), "real_return_max": max(real.values()), "real_return_signs": sign_counts(real.values()),
            "units": "levels_positive; monthly_returns_decimal; CAGR_and_tracking_error_annual_decimal",
        },
        "bindings": {
            "market_query_sha256": hashlib.sha256(MARKET_SQL.encode()).hexdigest(),
            "HICP_query_sha256": hashlib.sha256(HICP_SQL.encode()).hexdigest(),
            "market_private_extract_sha256": sha(PRIVATE_EXTRACT),
            "HICP_private_extract_sha256": sha(PRIVATE_HICP_EXTRACT),
            "FX_sha256": sha(FX_PATH), "SPYI_NAV_sha256": sha(SPYI_PATH), "JST_sha256": sha(JST_PATH), "preregistration_sha256": sha(PREREG),
        },
        "limitations": ["proxy_omits_global_small_caps_and_Canada", "fixed_regional_weights_differ_from_market_cap_index", "US_ETF_tax_and_expense_conventions_differ_from_Irish_UCITS", "historical_expanding_reference_is_equal_country_local_real_and_availability_conditioned", "cross_convention_shrinkage_is_not_a_current_expected_return_anchor", "yfinance_close_tr_is_a_normalized_mutable_source_whose_run_values_are_preserved_by_the_private_extract_hash", "translation_does_not_admit_expected_return_skill"],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    lines = [
        "# F12 Current Equity Translation Bridge Result v1", "", f"**Status: {result['status']}.**", "",
        "| Measure | Result |", "|---|---:|",
        f"| Complete monthly returns | {len(proxy)} |", f"| Modern proxy real CAGR | {recent_real:.2%} |",
        f"| Historical local-real static reference | {expanding:.2%} |", f"| Cross-convention 50/50 shrinkage sensitivity | {shrinkage:.2%} |",
        f"| SPYI overlap | {len(proxy_overlap)} months |", f"| Monthly return correlation | {correlation:.3f} |",
        f"| Annualized tracking error | {tracking_error:.2%} |", f"| Proxy minus SPYI relative annual return | {result['overlap_diagnostic']['relative_annualized_difference']:.2%} |", "",
        "The bridge resolves the missing-month problem only. The 6.73% observation is on the current EUR/Netherlands-real proxy convention; the 5.88% reference and 6.30% cross-convention blend are not. None is an admitted expected return, and the blend is prohibited from forward use without a common-convention reconciliation. No selection, allocation, deployment, orders, or trades are authorized.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "return_months": len(proxy), "result_sha256": sha(OUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
