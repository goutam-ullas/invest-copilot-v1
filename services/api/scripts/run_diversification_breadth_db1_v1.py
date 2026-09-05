#!/usr/bin/env python3
"""Run the preregistered DB1 effective-return-stream exploration."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.diversification_breadth_v1 import (
    breadth_metrics,
    candidate_extension,
    downside_panel,
    rolling_effective_rank,
)
from app.fund_policy.mf_direct_d0_v1 import build_strategy, compound_monthly
from app.fund_policy.mf_direct_d1_basis_v1 import negative_yield_price_proxy
from app.fund_policy.rebalancing_policy_v1 import simulate
from app.fund_policy.v6_modern_seven_point import POINT_WEIGHTS


OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
CORE = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
AQR = OWNER / "managed-futures-fast-path-v1/sources/aqr-tsmom-monthly.xlsx"
FUTURES = OWNER / "mf-direct-d0-v1/continuous-futures-snapshot.csv"
YIELDS = OWNER / "mf-direct-d1-recovery-v1/fred-treasury-yields-v1.csv"
QV = OWNER / "qv-r10-r14-history-v1/private-quarterly-paths-v1.json"
PREREG = ROOT / "docs/fund/diversification-breadth-db1-prereg-v1-2026-08-24.md"
PLAN = ROOT / "docs/fund/master-plan-v26-effective-return-streams-amendment-2026-08-24.md"
PUBLIC = ROOT / "docs/fund/diversification-breadth-db1-result-v1-2026-08-24.json"
SUMMARY = ROOT / "docs/fund/diversification-breadth-db1-summary-v1-2026-08-24.md"

RISKY = (
    "global_equity",
    "nominal_government_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
)
ORDER = (
    "global_equity",
    "nominal_government_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def performance(series: pd.Series, periods_per_year: int) -> dict[str, float | int]:
    values = series.dropna().astype(float)
    wealth = (1.0 + values).cumprod()
    drawdown = wealth / wealth.cummax() - 1.0
    volatility = float(values.std(ddof=1) * math.sqrt(periods_per_year))
    return {
        "observations": len(values),
        "annualized_arithmetic_return": float(values.mean() * periods_per_year),
        "annualized_volatility": volatility,
        "zero_rate_sharpe": float(values.mean() / values.std(ddof=1) * math.sqrt(periods_per_year)),
        "cagr": float(wealth.iloc[-1] ** (periods_per_year / len(values)) - 1.0),
        "maximum_drawdown": float(drawdown.min()),
    }


def series_sanity(series: pd.Series, *, units: str) -> dict[str, object]:
    values = series.dropna().astype(float).sort_index()
    if values.empty:
        raise ValueError("source sanity requires observations")

    def observations(sample: pd.Series) -> list[dict[str, object]]:
        return [
            {"period": str(period), "value": float(value)}
            for period, value in sample.items()
        ]

    return {
        "observations": len(values),
        "units": units,
        "first_three": observations(values.head(3)),
        "last_three": observations(values.tail(3)),
        "minimum": float(values.min()),
        "maximum": float(values.max()),
        "negative": int((values < 0).sum()),
        "zero": int((values == 0).sum()),
        "positive": int((values > 0).sum()),
    }


def read_core() -> tuple[pd.DataFrame, pd.Series]:
    raw = pd.read_csv(CORE)
    raw.index = pd.PeriodIndex(raw.pop("month"), freq="M")
    frame = pd.DataFrame({name: raw[f"return_{name}"].astype(float) for name in ORDER})
    return frame.loc[:, list(RISKY)], frame["cash"]


def point_returns(risky: pd.DataFrame, cash: pd.Series) -> dict[str, pd.Series]:
    combined = pd.concat([risky, cash.rename("cash")], axis=1)
    months = [str(value) for value in combined.index]
    sleeve_returns = combined.loc[:, list(ORDER)].to_numpy().tolist()
    output = {}
    for point in ("R10", "R12", "R14"):
        result = simulate(
            months=months,
            sleeve_returns=sleeve_returns,
            cash_returns=cash.tolist(),
            target_weights=POINT_WEIGHTS[point],
            policy="annual_plus_band_full",
        )
        output[point] = pd.Series(result["monthly_returns"], index=combined.index, name=point)
    return output


def read_aqr() -> pd.Series:
    workbook = openpyxl.load_workbook(AQR, read_only=True, data_only=True)
    values = {}
    for row in workbook["TSMOM Factors"].iter_rows(min_row=19, max_col=2, values_only=True):
        if isinstance(row[0], datetime) and isinstance(row[1], (int, float)):
            values[pd.Period(row[0], freq="M")] = float(row[1])
    return pd.Series(values, dtype=float, name="aqr_tsmom_excess").sort_index()


def read_recovered_direct() -> pd.Series:
    raw = pd.read_csv(FUTURES, parse_dates=["date"])
    futures = raw.pivot(index="date", columns="symbol", values="close").sort_index()
    yields = pd.read_csv(YIELDS, parse_dates=["date"]).set_index("date").sort_index()
    recovered = pd.DataFrame(index=futures.index.union(yields.index).sort_values())
    for root in ("ES", "6E", "6J", "6B", "ZC"):
        recovered[root] = futures[f"@{root}"]
    for root, series_id, duration in (
        ("ZT", "DGS2", 2.0),
        ("ZF", "DGS5", 4.5),
        ("ZN", "DGS10", 8.0),
        ("ZB", "DGS30", 16.0),
    ):
        recovered[root] = negative_yield_price_proxy(yields[series_id], duration=duration)
    classes = {
        "equity": ("ES",),
        "rates": ("ZT", "ZF", "ZN", "ZB"),
        "fx": ("6E", "6J", "6B"),
        "commodities": ("ZC",),
    }
    result = build_strategy(recovered, classes, one_way_cost_bps=2.0)
    monthly = compound_monthly(result["net_returns"])
    monthly.index = monthly.index.to_period("M")
    return monthly.rename("recovered_direct_trend_excess")


def read_qv() -> tuple[pd.Series, dict[str, pd.Series]]:
    paths = json.loads(QV.read_text(encoding="ascii"))["paths"]
    rows = [row for row in paths["R10_Q00"] if row["base_source"] == "exact"]
    active = pd.Series(
        {pd.Period(row["anchor"], freq="Q"): float(row["active_qv"]) for row in rows},
        name="qv_200_active_residual",
    ).sort_index()
    points = {}
    for point in ("R10", "R12", "R14"):
        exact = [row for row in paths[f"{point}_Q00"] if row["base_source"] == "exact"]
        points[point] = pd.Series(
            {pd.Period(row["anchor"], freq="Q"): float(row["base_return"]) for row in exact},
            name=point,
        ).sort_index()
    return active, points


def correlations(candidate: pd.Series, points: dict[str, pd.Series]) -> dict[str, float]:
    output = {}
    for point, series in points.items():
        aligned = pd.concat([candidate, series], axis=1).dropna()
        output[point] = float(aligned.corr().iloc[0, 1])
    return output


def extension_report(base: pd.DataFrame, candidate: pd.Series, *, rolling_window: int) -> dict[str, object]:
    aligned = pd.concat([base, candidate], axis=1).dropna()
    base_aligned = aligned.loc[:, list(base.columns)]
    extended = candidate_extension(base_aligned, aligned[candidate.name])
    down = downside_panel(aligned, reference="global_equity")
    extended["downside"] = candidate_extension(
        down.loc[:, list(base.columns)], down[candidate.name]
    )
    extended["rolling_before"] = rolling_effective_rank(base_aligned, window=rolling_window)
    extended["rolling_after"] = rolling_effective_rank(aligned, window=rolling_window)
    extended["candidate_performance"] = performance(aligned[candidate.name], 12 if rolling_window == 36 else 4)
    return extended


def main() -> int:
    risky, cash = read_core()
    points = point_returns(risky, cash)
    base = {
        "ordinary": breadth_metrics(risky),
        "rolling_36_month": rolling_effective_rank(risky, window=36),
        "equity_downside_20pct": breadth_metrics(downside_panel(risky, reference="global_equity")),
    }

    aqr = read_aqr()
    direct = read_recovered_direct()
    managed = {
        "aqr_tsmom": {
            **extension_report(risky, aqr, rolling_window=36),
            "correlation_to_frontier_points": correlations(aqr, points),
            "source_grade": "RESEARCH_INDEX_EXCESS_RETURN",
            "counting_status": "PROVISIONAL_ONE_STREAM",
        },
        "recovered_direct_trend": {
            **extension_report(risky, direct, rolling_window=36),
            "correlation_to_frontier_points": correlations(direct, points),
            "source_grade": "DISCOVERY_PROXY_WITH_LIQUIDITY_BLOCKER",
            "counting_status": "NOT_COUNTABLE_FOR_PORTFOLIO",
        },
    }

    qv, qv_points = read_qv()
    quarterly = (1.0 + risky).groupby(risky.index.asfreq("Q")).prod() - 1.0
    qv_report = {
        **extension_report(quarterly, qv, rolling_window=12),
        "correlation_to_frontier_points": correlations(qv, qv_points),
        "source_grade": "PIT_ACTIVE_RETURN_POST_RESULT_CONSTRUCTION",
        "counting_status": "PROVISIONAL_ACTIVE_RESIDUAL_ONLY",
    }

    atlas = [
        {"stream": "global_equity_beta", "role": "balanced_beta", "status": "COUNTABLE_BASE", "driver": "growth_and_equity_risk_premium"},
        {"stream": "nominal_duration", "role": "balanced_beta", "status": "COUNTABLE_BASE_REGIME_CONDITIONAL", "driver": "disinflation_and_growth_disappointment"},
        {"stream": "inflation_linked_bonds", "role": "balanced_beta", "status": "COUNTABLE_BASE_PARTIALLY_DUPLICATED", "driver": "real_rates_and_realized_inflation"},
        {"stream": "gold", "role": "balanced_beta", "status": "COUNTABLE_BASE", "driver": "real_rates_currency_confidence_and_crisis_demand"},
        {"stream": "broad_commodities", "role": "balanced_beta", "status": "COUNTABLE_BASE_IMPLEMENTATION_BLOCKED_BY_EXXY", "driver": "inflation_and_supply_shocks"},
        {"stream": "cash", "role": "liquidity_collateral", "status": "NOT_RISK_RANKED", "driver": "short_rates_and_liquidity"},
        {"stream": "managed_futures_trend", "role": "independent_overlay", "status": "PROVISIONAL_MECHANISM_PRODUCT_UNADMITTED", "driver": "cross_asset_time_series_trend"},
        {"stream": "qv_active_residual", "role": "return_satellite", "status": "PROVISIONAL_FORWARD_AND_IMPLEMENTATION_PENDING", "driver": "quality_value_security_selection_net_of_equity_beta"},
        {"stream": "regional_sector_theme_equity", "role": "core_or_satellite", "status": "DUPLICATED_EQUITY_BETA_UNLESS_ACTIVE_RESIDUAL_PROVEN", "driver": "growth_and_equity_beta"},
        {"stream": "tail_insurance", "role": "hedge", "status": "NOT_POSITIVE_RETURN_STREAM_PREMIUM_BUDGET_BLOCKED", "driver": "convex_crisis_payoff_with_negative_carry"},
        {"stream": "catastrophe_risk", "role": "diversifier", "status": "PLAUSIBLE_DATA_AND_PRODUCT_BLOCKED", "driver": "insured_event_risk"},
        {"stream": "cross_asset_carry", "role": "independent_overlay", "status": "PLAUSIBLE_NOT_YET_RESEARCHED", "driver": "risk_transfer_and_term_structure_carry"},
        {"stream": "market_neutral_relative_value", "role": "independent_overlay", "status": "PLAUSIBLE_DATA_SHORTING_AND_COST_BLOCKED", "driver": "relative_mispricing_net_of_market_beta"},
        {"stream": "lead_analyst", "role": "capability", "status": "NO_MATURE_RETURN_LEDGER", "driver": "security_specific_fundamental_forecast"},
        {"stream": "crypto", "role": "candidate_asset", "status": "NOT_COUNTABLE_WITHOUT_RESIDUAL_AND_TAIL_EVIDENCE", "driver": "liquidity_adoption_and_risk_appetite"},
        {"stream": "stablecoins", "role": "cash_or_credit_expression", "status": "NOT_SEPARATE_RETURN_STREAM", "driver": "short_rates_credit_and_operational_risk"},
        {"stream": "owner_real_estate", "role": "external_balance_sheet", "status": "REQUIRES_OWNER_EXPOSURE_INPUT", "driver": "local_growth_inflation_rates_and_leverage"},
    ]

    payload = {
        "artifact": "diversification_breadth_db1_result_v1",
        "as_of_date": "2026-08-24",
        "status": "COMPLETE_RESEARCH_ONLY_EFFECTIVE_BREADTH_EXPLORATION",
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
        "base_five_risky_streams": base,
        "managed_futures_candidates": managed,
        "qv_active_residual": qv_report,
        "source_content_sanity": {
            "core_monthly_total_returns": {
                column: series_sanity(risky[column], units="decimal monthly total return in EUR")
                for column in risky.columns
            },
            "aqr_tsmom": series_sanity(aqr, units="decimal monthly excess return"),
            "recovered_direct_trend": series_sanity(
                direct, units="decimal monthly net research-proxy return"
            ),
            "qv_active_residual": series_sanity(
                qv, units="decimal quarterly active return over exact comparator"
            ),
        },
        "return_stream_atlas": atlas,
        "lineage": {
            "plan_sha256": digest(PLAN),
            "preregistration_sha256": digest(PREREG),
            "core_panel_sha256": digest(CORE),
            "aqr_workbook_sha256": digest(AQR),
            "futures_snapshot_sha256": digest(FUTURES),
            "yield_snapshot_sha256": digest(YIELDS),
            "qv_paths_sha256": digest(QV),
        },
        "limitations": [
            "modern base has only 182 monthly observations and one dominant post_2011 regime",
            "downside conditioning reduces the sample and does not estimate crisis probabilities",
            "correlation and effective-rank estimates are descriptive and unstable",
            "AQR TSMOM is a research index and no funded product inherits its return",
            "recovered direct trend is liquidity blocked and uses discovery-grade pre-launch proxies",
            "QV has 60 exact quarterly observations and its 200-stock construction followed prior results",
            "no expected-return estimate, optimizer, weight or portfolio admission follows",
        ],
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({
        "status": payload["status"],
        "base_effective_rank": base["ordinary"]["eigenvalue_effective_rank"],
        "base_downside_effective_rank": base["equity_downside_20pct"]["eigenvalue_effective_rank"],
        "aqr_delta": managed["aqr_tsmom"]["delta_eigenvalue_effective_rank"],
        "direct_delta": managed["recovered_direct_trend"]["delta_eigenvalue_effective_rank"],
        "qv_delta": qv_report["delta_eigenvalue_effective_rank"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
