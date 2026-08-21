#!/usr/bin/env python3
"""Execute the frozen EQA2 equity-architecture falsification."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
REGIONAL_SOURCE = OWNER / "v20-global-equity-architecture-v1/adjusted-levels.json"
JST_SOURCE = OWNER / "d4-source-data/JSTdatasetR6.dta"
OUTPUT = ROOT / "docs/fund/eqa2-equity-architecture-falsification-result-v1-2026-08-19.json"
PREREGISTRATION = ROOT / "docs/fund/master-plan-v21-equity-architecture-falsification-2026-08-19.md"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> dict[str, float]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["date"]: float(row["value"]) for row in csv.DictReader(handle) if row["value"] not in {"", "."}}


def _monthly_returns(values: dict[str, float]) -> dict[str, float]:
    levels = {}
    for day, value in sorted(values.items()):
        levels[day[:7]] = value
    months = sorted(levels)
    return {end: levels[end] / levels[start] - 1 for start, end in zip(months, months[1:])}


def _align(series: dict[str, dict[str, float]]) -> tuple[list[str], dict[str, list[float]]]:
    months = sorted(set.intersection(*(set(values) for values in series.values())))
    return months, {name: [values[month] for month in months] for name, values in series.items()}


def _static_candidates(months, regional):
    from app.fund_policy.eqa2_equity_architecture import STATIC_WEIGHTS
    from app.fund_policy.v20_global_equity_architecture import annual_rebalanced_returns

    output = {}
    turnover = {}
    for name, weights in STATIC_WEIGHTS.items():
        output[name], turnover[name] = annual_rebalanced_returns(months, regional, weights)
    return output, turnover


def main(output: Path = OUTPUT) -> int:
    if output.exists():
        raise FileExistsError(output)
    from app.fund_policy.d4g_global_feasibility import REQUIRED_FIELDS
    from app.fund_policy.eqa2_equity_architecture import (
        STATIC_WEIGHTS, century_episodes, century_equity_series,
        lagged_inverse_volatility_returns, modern_leadership_summary,
        pairwise_regret, scenario_table, series_metrics, spyi_decomposition,
    )

    daily = json.loads(REGIONAL_SOURCE.read_text(encoding="ascii"))
    fx = _read_csv(OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv")
    spyi_usd = _read_csv(OWNER / "issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv")
    symbols = {
        "US_LARGE": "SPY", "DEVELOPED_EX_US": "EFA",
        "EMERGING": "EEM", "US_SMALL": "IWM",
    }
    regional_maps = {}
    for role, symbol in symbols.items():
        eur = {day: float(level) / fx[day] for day, level in daily[symbol].items() if day in fx and fx[day] > 0}
        regional_maps[role] = _monthly_returns(eur)
    spyi = _monthly_returns({day: level / fx[day] for day, level in spyi_usd.items() if day in fx and fx[day] > 0})

    long_months, long_regional = _align(regional_maps)
    inverse_map, inverse_weights, inverse_turnover = lagged_inverse_volatility_returns(long_months, long_regional)

    exact_months, exact_aligned = _align({**regional_maps, "SPYI_EXACT": spyi, "LAGGED_INVERSE_VOL": inverse_map})
    exact_spyi = exact_aligned.pop("SPYI_EXACT")
    exact_inverse = exact_aligned.pop("LAGGED_INVERSE_VOL")
    exact_static, exact_turnover = _static_candidates(exact_months, exact_aligned)
    exact_candidates = {
        "SPYI_EXACT": exact_spyi,
        "US_ONLY": exact_aligned["US_LARGE"],
        **exact_static,
        "LAGGED_INVERSE_VOL": exact_inverse,
    }
    exact = {
        "window": {"first_month": exact_months[0], "last_month": exact_months[-1], "observations": len(exact_months)},
        "metrics": {name: series_metrics(values, 12) for name, values in exact_candidates.items()},
        "pairwise_regret_10y": pairwise_regret(exact_candidates, horizon=120, periods_per_year=12),
        "pairwise_regret_15y": pairwise_regret(exact_candidates, horizon=180, periods_per_year=12),
        "leadership": modern_leadership_summary(exact_months, exact_aligned, exact_candidates),
        "spyi_return_decomposition": spyi_decomposition(exact_spyi, exact_aligned),
        "mean_annual_one_way_turnover": {**exact_turnover, "LAGGED_INVERSE_VOL": inverse_turnover},
    }

    extended_static, extended_turnover = _static_candidates(long_months, long_regional)
    extended_candidates = {"US_ONLY": long_regional["US_LARGE"], **extended_static}
    dynamic_months, dynamic_aligned = _align({**regional_maps, "LAGGED_INVERSE_VOL": inverse_map})
    dynamic_inverse = dynamic_aligned.pop("LAGGED_INVERSE_VOL")
    dynamic_static, _ = _static_candidates(dynamic_months, dynamic_aligned)
    dynamic_candidates = {"US_ONLY": dynamic_aligned["US_LARGE"], **dynamic_static, "LAGGED_INVERSE_VOL": dynamic_inverse}
    extended = {
        "static_window": {"first_month": long_months[0], "last_month": long_months[-1], "observations": len(long_months)},
        "static_metrics": {name: series_metrics(values, 12) for name, values in extended_candidates.items()},
        "static_pairwise_regret_10y": pairwise_regret(extended_candidates, horizon=120, periods_per_year=12),
        "dynamic_common_window": {"first_month": dynamic_months[0], "last_month": dynamic_months[-1], "observations": len(dynamic_months)},
        "dynamic_common_metrics": {name: series_metrics(values, 12) for name, values in dynamic_candidates.items()},
        "dynamic_pairwise_regret_10y": pairwise_regret(dynamic_candidates, horizon=120, periods_per_year=12),
        "mean_annual_one_way_turnover": {**extended_turnover, "LAGGED_INVERSE_VOL": inverse_turnover},
        "inverse_vol_rebalance_weights": inverse_weights,
    }

    frame = pd.read_stata(JST_SOURCE, columns=list(REQUIRED_FIELDS), convert_categoricals=False)
    frame = frame.where(pd.notna(frame), None)
    raw_rows = [{field: row[field] for field in REQUIRED_FIELDS} for row in frame.to_dict("records")]
    century = {}
    for panel in ("AVAILABILITY_CONDITIONED", "CLEAN_LAGGED"):
        years, candidate_series, metadata = century_equity_series(raw_rows, panel)
        century[panel] = {
            "window": {"first_year": years[0], "last_year": years[-1], "observations": len(years)},
            "metrics": {name: series_metrics(values, 1) for name, values in candidate_series.items()},
            "pairwise_regret_10y": pairwise_regret(candidate_series, horizon=10, periods_per_year=1),
            "pairwise_regret_15y": pairwise_regret(candidate_series, horizon=15, periods_per_year=1),
            "episodes": century_episodes(years, candidate_series),
            **metadata,
        }

    static_scenarios = scenario_table({
        "US_ONLY": {"US_LARGE": 1.0, "DEVELOPED_EX_US": 0.0, "EMERGING": 0.0, "US_SMALL": 0.0},
        **STATIC_WEIGHTS,
    })
    result = {
        "schema_version": "1.0", "artifact": "eqa2_equity_architecture_falsification",
        "as_of_date": "2026-08-19", "status": "RESEARCH_COMPLETE_NO_SELECTION",
        "modern_exact": exact, "modern_extended_proxy": extended,
        "century_stress": century, "forward_scenario_arithmetic": static_scenarios,
        "bindings": {
            "preregistration_sha256": _sha(PREREGISTRATION),
            "regional_source_sha256": _sha(REGIONAL_SOURCE),
            "spyi_official_history_sha256": _sha(OWNER / "issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv"),
            "fx_source_sha256": _sha(OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"),
            "jst_source_sha256": _sha(JST_SOURCE),
        },
        "limitations": [
            "SPYI is exact only in the modern window and is not backfilled before inception.",
            "SPY EFA EEM and IWM are US-listed discovery proxies, not exact EEA UCITS implementations.",
            "JST century candidates are Netherlands-base unhedged country proxies and not historical market-cap indexes.",
            "Availability-conditioned century membership is non-investable and current-year observable.",
            "Current static security and index definitions do not reconstruct historical real-time index membership.",
            "Scenario returns are transparent assumptions without assigned probabilities.",
            "D3 costs and provisional tax remain separate and may reverse small differences.",
        ],
        "authority": {"research_only": True, "selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"output": str(output), "exact_window": result["modern_exact"]["window"], "century_panels": list(century)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
