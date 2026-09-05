#!/usr/bin/env python3
"""Run the one-shot discovery-grade direct managed-futures test."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import bindparam, text


ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))
load_dotenv(ROOT / "services/.env", override=False)

from app.db import get_engine
from app.fund_policy.managed_futures_mechanism_v1 import evaluate
from app.fund_policy.mf_direct_d0_v1 import build_strategy, compound_monthly, performance
from app.fund_policy.rebalancing_policy_v1 import simulate
from app.fund_policy.v6_modern_seven_point import POINT_WEIGHTS


SYMBOL_CLASSES = {
    "equity": ("@ES", "@NQ"),
    "rates": ("@ZT", "@ZF", "@ZN", "@ZB"),
    "fx": ("@6E", "@6J", "@6B"),
    "commodities": ("@CL", "@GC", "@SI", "@NG", "@HG", "@ZC"),
}
SYMBOLS = tuple(symbol for members in SYMBOL_CLASSES.values() for symbol in members)
OWNER = API / ".fund-account-truth/pilot_project_owner_personal_fund"
PRIVATE = OWNER / "mf-direct-d0-v1"
SNAPSHOT = PRIVATE / "continuous-futures-snapshot.csv"
AQR = OWNER / "managed-futures-fast-path-v1/sources/aqr-tsmom-monthly.xlsx"
PANEL = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
PUBLIC = ROOT / "docs/fund/mf-direct-d0-result-v1-2026-08-22.json"
ORDER = (
    "return_global_equity",
    "return_nominal_government_bonds",
    "return_inflation_linked_bonds",
    "return_gold",
    "return_broad_commodities",
    "return_cash",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_once(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, pending = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def acquire_snapshot() -> None:
    if SNAPSHOT.exists():
        return
    statement = text(
        "SELECT symbol, ts, close, source FROM market_price_daily "
        "WHERE region='us' AND symbol IN :symbols ORDER BY ts, symbol"
    ).bindparams(bindparam("symbols", expanding=True))
    with get_engine().connect() as connection:
        rows = connection.execute(statement, {"symbols": list(SYMBOLS)}).fetchall()
    if not rows or {row.symbol for row in rows} != set(SYMBOLS):
        raise ValueError("database snapshot does not contain the frozen universe")
    lines = ["symbol,date,close,source"]
    for row in rows:
        if row.source != "yfinance":
            raise ValueError("unexpected source in frozen universe")
        lines.append(f"{row.symbol},{row.ts.date().isoformat()},{float(row.close):.17g},{row.source}")
    _write_once(SNAPSHOT, ("\n".join(lines) + "\n").encode("ascii"))


def read_prices() -> pd.DataFrame:
    frame = pd.read_csv(SNAPSHOT, parse_dates=["date"])
    prices = frame.pivot(index="date", columns="symbol", values="close").sort_index()
    return prices.loc[:, list(SYMBOLS)]


def read_aqr() -> pd.Series:
    workbook = openpyxl.load_workbook(AQR, read_only=True, data_only=True)
    values = {}
    for row in workbook["TSMOM Factors"].iter_rows(min_row=19, max_col=2, values_only=True):
        if isinstance(row[0], datetime) and isinstance(row[1], (int, float)):
            values[pd.Timestamp(row[0]).to_period("M").to_timestamp("M")] = float(row[1])
    return pd.Series(values, dtype=float).sort_index()


def source_sanity(prices: pd.DataFrame) -> dict[str, object]:
    output = {}
    for symbol in prices:
        valid = prices[symbol].dropna()
        output[symbol] = {
            "first_date": valid.index[0].date().isoformat(),
            "last_date": valid.index[-1].date().isoformat(),
            "observations": len(valid),
            "minimum": float(valid.min()),
            "maximum": float(valid.max()),
            "nonpositive": int((valid <= 0).sum()),
            "first_three": [float(value) for value in valid.iloc[:3]],
            "last_three": [float(value) for value in valid.iloc[-3:]],
        }
    return output


def cumulative(values: pd.Series) -> float:
    return float((1.0 + values).prod() - 1.0)


def main(*, public: Path = PUBLIC, artifact: str = "mf_direct_d0_result_v1", lineage: dict[str, object] | None = None) -> int:
    if public.exists():
        raise RuntimeError("one-shot public result already exists")
    acquire_snapshot()
    prices = read_prices()
    primary = build_strategy(prices, SYMBOL_CLASSES, one_way_cost_bps=2.0)
    sensitivity = build_strategy(prices, SYMBOL_CLASSES, one_way_cost_bps=5.0)
    primary_returns = primary["net_returns"]
    sensitivity_returns = sensitivity["net_returns"]
    primary_monthly = compound_monthly(primary_returns)
    sensitivity_monthly = compound_monthly(sensitivity_returns)

    split = len(primary_returns) // 2
    halves = {
        "first": performance(primary_returns.iloc[:split]),
        "second": performance(primary_returns.iloc[split:]),
    }
    crisis_windows = {}
    for label, start, end in (
        ("global_financial_crisis", "2007-10-01", "2009-03-31"),
        ("covid_shock", "2020-02-01", "2020-04-30"),
        ("stock_bond_inflation_shock", "2022-01-01", "2022-10-31"),
    ):
        window = primary_returns.loc[start:end]
        crisis_windows[label] = {
            "start": start,
            "end": end,
            "observations": len(window),
            "cumulative_excess_return": cumulative(window),
        }

    aqr = read_aqr()
    common_aqr = pd.concat([primary_monthly.rename("direct"), aqr.rename("aqr")], axis=1).dropna()
    aqr_correlation = float(common_aqr.corr().iloc[0, 1])

    panel_rows = list(csv.DictReader(PANEL.open(encoding="utf-8", newline="")))
    strategy_by_month = {index.strftime("%Y-%m"): float(value) for index, value in primary_monthly.items()}
    overlap = [row for row in panel_rows if row["month"] in strategy_by_month]
    months = [row["month"] for row in overlap]
    sleeve_returns = [[float(row[key]) for key in ORDER] for row in overlap]
    cash = [row[-1] for row in sleeve_returns]
    base_returns = {
        point: simulate(
            months=months,
            sleeve_returns=sleeve_returns,
            cash_returns=cash,
            target_weights=POINT_WEIGHTS[point],
            policy="annual_plus_band_full",
        )["monthly_returns"]
        for point in ("R10", "R12", "R14")
    }
    frontier = evaluate(
        base_returns=base_returns,
        cash_returns=cash,
        trend_excess_returns=[strategy_by_month[month] for month in months],
        annual_fee=0.0,
    )

    primary_metrics = performance(primary_returns)
    sensitivity_metrics = performance(sensitivity_returns)
    positive_crises = sum(item["cumulative_excess_return"] > 0 for item in crisis_windows.values())
    ten_percent_frontier = all(
        frontier["points"][point]["doses"]["10pct"]["delta_cash_excess_sharpe"] > 0
        and frontier["points"][point]["doses"]["10pct"]["delta_maximum_drawdown"] >= 0
        for point in ("R10", "R12", "R14")
    )
    gates = {
        "primary_sharpe_at_least_0_50": primary_metrics["sharpe"] >= 0.50,
        "both_halves_positive": all(item["cagr"] > 0 for item in halves.values()),
        "five_bp_sharpe_at_least_0_30": sensitivity_metrics["sharpe"] >= 0.30,
        "at_least_two_positive_crises": positive_crises >= 2,
        "aqr_monthly_correlation_at_least_0_20": aqr_correlation >= 0.20,
        "r10_r14_ten_percent_frontier_gate": ten_percent_frontier,
    }
    supportive = all(gates.values())
    years = len(primary_returns) / 252.0
    payload = {
        "artifact": artifact,
        "as_of_date": "2026-08-22",
        "status": "COMPLETE_ONE_SHOT_DISCOVERY_ONLY",
        "source_grade": "DISCOVERY_CONTINUOUS_PROXY_UNBOUND_ROLLS",
        "universe": SYMBOL_CLASSES,
        "source_sanity": source_sanity(prices),
        "span": {
            "first_strategy_date": primary_returns.index[0].date().isoformat(),
            "last_strategy_date": primary_returns.index[-1].date().isoformat(),
            "daily_observations": len(primary_returns),
            "monthly_observations": len(primary_monthly),
        },
        "primary_2bp": {
            "performance": primary_metrics,
            "annualized_one_way_turnover": float(primary["turnover"].sum() / years),
            "annualized_cost": float(primary["costs"].sum() / years),
            "average_gross_notional": float(primary["gross_notional"].mean()),
            "maximum_gross_notional": float(primary["gross_notional"].max()),
            "invalid_price_counts": primary["invalid_price_counts"],
        },
        "cost_sensitivity_5bp": {
            "performance": sensitivity_metrics,
            "annualized_cost": float(sensitivity["costs"].sum() / years),
        },
        "chronological_halves": halves,
        "crisis_windows": crisis_windows,
        "aqr_comparison": {
            "common_months": len(common_aqr),
            "first_month": common_aqr.index[0].strftime("%Y-%m"),
            "last_month": common_aqr.index[-1].strftime("%Y-%m"),
            "monthly_return_correlation": aqr_correlation,
        },
        "frontier_overlap": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "frontier": frontier,
        "gates": gates,
        "disposition": (
            "SUPPORT_MF_D1_CONTRACT_AND_GRANULARITY_CENSUS_ONLY"
            if supportive else "RETIRE_EXACT_MF_DIRECT_D0_HYPOTHESIS"
        ),
        "limitations": [
            "continuous proxy rolls are unbound and may create or suppress returns",
            "individual contracts, expiry rules, open interest, spreads, margin and integer sizing are absent",
            "retrospective Yahoo history is mutable and not point-in-time archived",
            "nonpositive prices are excluded rather than reconstructed as contract dollar PnL",
            "results cannot establish implementable direct-futures performance",
        ],
        "bindings": {"private_snapshot_sha256": digest(SNAPSHOT), "aqr_workbook_sha256": digest(AQR), "exact_eur_panel_sha256": digest(PANEL)},
        "authority": {"research_only": True, "derivatives_activation": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    if lineage is not None:
        payload["lineage"] = lineage
    public.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps({"status": payload["status"], "gates": gates, "disposition": payload["disposition"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
