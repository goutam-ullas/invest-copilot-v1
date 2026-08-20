#!/usr/bin/env python3
"""Execute the V20 regional-grid and exact single-fund diagnostics."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PRIVATE = OWNER / "v20-global-equity-architecture-v1"
OUTPUT = ROOT / "docs/fund/v20-global-equity-architecture-result-v3-2026-08-19.json"
SYMBOLS = [
    "SPY", "EFA", "EEM", "IWM", "SPYI.DE", "IUSQ.DE", "VWCE.DE", "WEBN.DE", "FWRA.DE",
    "AVWC.DE", "JPGL.DE", "IBCZ.DE",
]
PRODUCTS = {
    "SPYI": {"ticker": "SPYI.DE", "isin": "IE00B3YLTY66", "role": "all_country_all_cap_control"},
    "IUSQ": {"ticker": "IUSQ.DE", "isin": "IE00B6R52259", "role": "all_country_large_mid_alternative"},
    "VWCE": {"ticker": "VWCE.DE", "isin": "IE00BK5BQT80", "role": "ftse_all_world_large_mid_alternative"},
    "WEBN": {"ticker": "WEBN.DE", "isin": "IE0003XJA0J9", "role": "short_history_low_cost_all_country_alternative"},
    "FWRA": {"ticker": "FWRA.DE", "isin": "IE000716YHJ7", "role": "all_world_alternative"},
    "AVWC": {"ticker": "AVWC.DE", "isin": "IE000RJECXS5", "role": "active_global_value_profitability_core"},
    "JPGL": {"ticker": "JPGL.DE", "isin": "IE00BJRCLL96", "role": "global_value_quality_momentum_core"},
    "IBCZ": {"ticker": "IBCZ.DE", "isin": "IE00BZ0PKT83", "role": "world_multifactor_including_low_volatility"},
}


def _fx() -> dict[str, float]:
    path = OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
    with path.open(encoding="ascii", newline="") as handle:
        return {row["date"]: float(row["value"]) for row in csv.DictReader(handle)}


def _official_spyi_eur(fx: dict[str, float]) -> dict[str, float]:
    path = OWNER / "issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        usd = {row["date"]: float(row["value"]) for row in csv.DictReader(handle) if row["value"] not in {"", "."}}
    return {day: level / fx[day] for day, level in usd.items() if day in fx and fx[day] > 0}


def _month_levels(values: dict[str, float]) -> dict[str, float]:
    result = {}
    for day, value in sorted(values.items()):
        result[day[:7]] = value
    return result


def _monthly_returns(values: dict[str, float]) -> dict[str, float]:
    levels = _month_levels(values)
    months = sorted(levels)
    return {end: levels[end] / levels[start] - 1 for start, end in zip(months, months[1:])}


def _download() -> tuple[dict[str, dict[str, float]], dict]:
    import yfinance as yf
    frame = yf.download(SYMBOLS, start="2003-01-01", auto_adjust=True, actions=False,
                        progress=False, threads=True, group_by="ticker")
    values, census = {}, {}
    for symbol in SYMBOLS:
        try:
            series = frame[symbol]["Close"].dropna()
        except Exception:
            series = []
        rows = {str(index)[:10]: float(value) for index, value in getattr(series, "items", lambda: [])()}
        values[symbol] = rows
        census[symbol] = {
            "observations": len(rows), "first_date": min(rows) if rows else None,
            "last_date": max(rows) if rows else None,
            "first_3": list(rows.items())[:3], "last_3": list(rows.items())[-3:],
            "minimum": min(rows.values()) if rows else None, "maximum": max(rows.values()) if rows else None,
            "units": "vendor adjusted-close level in listing currency",
        }
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = json.dumps(values, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    (PRIVATE / "adjusted-levels.json").write_bytes(raw)
    return values, {"content_sha256": hashlib.sha256(raw).hexdigest(), "series": census}


def _aligned(series: dict[str, dict[str, float]]) -> tuple[list[str], dict[str, list[float]]]:
    months = sorted(set.intersection(*(set(values) for values in series.values())))
    return months, {name: [values[month] for month in months] for name, values in series.items()}


def main() -> int:
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    from app.fund_policy.v20_global_equity_architecture import (
        annual_rebalanced_returns, architecture_grid, measure, pareto_ids,
    )

    daily, census = _download()
    fx = _fx()
    regional = {}
    for symbol, role in (("SPY", "US_LARGE"), ("EFA", "DEVELOPED_EX_US"),
                         ("EEM", "EMERGING"), ("IWM", "US_SMALL")):
        eur = {day: level / fx[day] for day, level in daily[symbol].items() if day in fx and fx[day] > 0}
        regional[role] = _monthly_returns(eur)
    spyi = _monthly_returns(_official_spyi_eur(fx))
    months, aligned = _aligned({**regional, "SPYI": spyi})
    benchmark = aligned.pop("SPYI")

    grid_results = []
    for ordinal, definition in enumerate(architecture_grid()):
        target = {name: float(definition[name]) for name in aligned}
        candidate, turnover = annual_rebalanced_returns(months, aligned, target)
        result = measure(candidate, benchmark, seed=20260819 + ordinal)
        grid_results.append({**definition, **result, "mean_annual_one_way_turnover": turnover})

    baseline_definition = next(row for row in grid_results if row["architecture_id"] == "US60_DX25_EM10_SC05")
    baseline_returns, _ = annual_rebalanced_returns(
        months, aligned, {name: float(baseline_definition[name]) for name in aligned},
    )
    long_months, long_aligned = _aligned(regional)
    long_baseline, _ = annual_rebalanced_returns(
        long_months, long_aligned,
        {"US_LARGE": 0.60, "DEVELOPED_EX_US": 0.25, "EMERGING": 0.10, "US_SMALL": 0.05},
    )
    long_grid = []
    for ordinal, definition in enumerate(architecture_grid()):
        target = {name: float(definition[name]) for name in long_aligned}
        candidate, turnover = annual_rebalanced_returns(long_months, long_aligned, target)
        result = measure(candidate, long_baseline, seed=20261819 + ordinal)
        long_grid.append({**definition, **result, "mean_annual_one_way_turnover": turnover})

    product_results = {}
    for name, product in PRODUCTS.items():
        ticker = product["ticker"]
        if name == "SPYI":
            product_results[name] = {
                **product, "status": "EXACT_OFFICIAL_NAV_CONTROL",
                "first_month": months[0], "last_month": months[-1],
                **measure(benchmark, benchmark, seed=20260819),
            }
            continue
        if not daily[ticker]:
            product_results[name] = {**product, "status": "UNAVAILABLE_FROM_FROZEN_PUBLIC_SOURCE"}
            continue
        candidate = _monthly_returns(daily[ticker])
        common = sorted(set(candidate) & set(spyi))
        if len(common) < 60:
            product_results[name] = {
                **product, "status": "SHORT_IMPLEMENTATION_HISTORY_ONLY",
                "common_months": len(common), "first_month": common[0] if common else None,
                "last_month": common[-1] if common else None,
            }
            continue
        measured = measure([candidate[month] for month in common], [spyi[month] for month in common], seed=20260819)
        product_results[name] = {
            **product, "status": "IMPLEMENTATION_DIAGNOSTIC_ONLY",
            "first_month": common[0], "last_month": common[-1], **measured,
        }

    robust = sorted(row["architecture_id"] for row in grid_results if row["robust_challenger"])
    long_robust = sorted(row["architecture_id"] for row in long_grid if row["robust_challenger"])
    payload = {
        "schema_version": "3.0", "artifact": "v20_global_equity_architecture_result",
        "as_of_date": "2026-08-19", "exact_window": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "long_proxy_window": {"first_month": long_months[0], "last_month": long_months[-1], "observations": len(long_months)},
        "grid_size": len(grid_results), "exact_spyi_grid": grid_results,
        "long_proxy_grid": long_grid, "exact_spyi_robust_challengers": robust,
        "long_proxy_robust_challengers": long_robust,
        "exact_spyi_pareto_ids": pareto_ids(grid_results), "long_proxy_pareto_ids": pareto_ids(long_grid),
        "single_fund_diagnostics": product_results, "source_census": census,
        "supersedes": {
            "v1": "INVALID_SPYI_SECONDARY_MARKET_SPLIT_DISCONTINUITY",
            "v2": "VALID_REGIONAL_GRID_EXTENDED_BY_V3_WITH_THREE_PREVIOUSLY_SELECTED_SYSTEMATIC_CORE_PRODUCTS",
        },
        "interpretation": {
            "baseline": "SPYI remains the exact implementation control; 60/25/10/5 is only the long proxy control.",
            "selection": "No maximum-return or maximum-Sharpe grid cell is selected.",
            "qv_overlay": "Deferred until QVC1 disposition; no failed or unresolved QV product is embedded in the grid.",
        },
        "limitations": [
            "SPY, EFA, EEM, and IWM are US-listed discovery proxies, not exact UCITS products or perfect region indexes.",
            "SPY omits US mid/small companies and IWM overlaps the conceptual US market; weights are architecture probes, not index replications.",
            "Adjusted market prices include secondary-market noise and do not replace issuer NAV, tax, lending, tracking, or D3 evidence.",
            "Historical regional weights are not expected-return forecasts and cannot authorize selection.",
        ],
        "authority": {"research_only": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"output": str(OUTPUT), "grid_size": len(grid_results), "robust": robust, "long_robust": long_robust}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
