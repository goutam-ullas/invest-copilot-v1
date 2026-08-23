#!/usr/bin/env python3
"""Execute the frozen V15 EUR proxy frontier-shift test once."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.v15_proxy_frontier_shift_v1 import (  # noqa: E402
    WEIGHT_LADDER,
    disposition,
    match_risk_with_cash,
    performance_metrics,
    portfolio_returns,
    substitute_weights,
)


PREREG = ROOT / "docs/fund/v15-program-b-proxy-frontier-shift-preregistration-v1-2026-08-21.md"
ROLE_RESULT = ROOT / "docs/fund/v15-program-b-proxy-role-falsification-result-v1-2026-08-21.json"
BASE_PANEL = ROOT / "docs/fund/v14-extended-modern-joint-panel-v1-2026-08-21.csv"
FRONTIER = ROOT / "docs/fund/v14-robust-frontier-kit-v1-2026-08-21.json"
FX = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv"
OUT_JSON = ROOT / "docs/fund/v15-program-b-proxy-frontier-shift-result-v1-2026-08-21.json"
OUT_CSV = ROOT / "docs/fund/v15-program-b-proxy-frontier-shift-cells-v1-2026-08-21.csv"
OUT_MD = ROOT / "docs/fund/v15-program-b-proxy-frontier-shift-result-v1-2026-08-21.md"

CANDIDATES = {
    "EFA": "global_equity",
    "EEM": "global_equity",
    "VNQ": "global_equity",
    "LQD": "nominal_bonds",
    "HYG": "nominal_bonds",
    "TLT": "nominal_bonds",
}
START_MONTH = "2008-01"
END_MONTH = "2026-06"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def database_url() -> str:
    from dotenv import dotenv_values

    env = dotenv_values(ROOT / "services/.env")
    value = env.get("DATABASE_URL") or env.get("NEON_CONN_STR")
    if not value:
        raise RuntimeError("owner-controlled Neon connection is unavailable")
    return str(value)


def read_base() -> tuple[list[str], dict[str, np.ndarray]]:
    with BASE_PANEL.open(newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if START_MONTH <= row["month"] <= END_MONTH]
    months = [row["month"] for row in rows]
    if len(months) != len(set(months)) or months != sorted(months):
        raise RuntimeError("base panel months are duplicated or unordered")
    sleeves = {
        "broad_commodities": "return_broad_commodities",
        "cash": "return_cash",
        "global_equity": "return_global_equity",
        "gold": "return_gold",
        "inflation_linked_bonds": "return_inflation_linked_bonds",
        "nominal_bonds": "return_nominal_government_bonds",
    }
    return months, {
        sleeve: np.array([float(row[column]) for row in rows], dtype=float)
        for sleeve, column in sleeves.items()
    }


def read_fx_monthly() -> dict[str, float]:
    monthly: dict[str, tuple[str, float]] = {}
    with FX.open(newline="") as handle:
        for row in csv.DictReader(handle):
            month = row["date"][:7]
            if "2007-12" <= month <= END_MONTH:
                current = monthly.get(month)
                if current is None or row["date"] > current[0]:
                    monthly[month] = (row["date"], float(row["value"]))
    return {month: value for month, (_, value) in monthly.items()}


def read_candidate_levels() -> dict[str, dict[str, float]]:
    from sqlalchemy import create_engine, text

    query = text("""
        WITH daily AS (
          SELECT upper(symbol) AS symbol, CAST(ts AS date) AS day,
                 min(close_tr) AS lo, max(close_tr) AS hi
          FROM market_price_daily
          WHERE upper(symbol) = ANY(:symbols) AND close_tr IS NOT NULL
            AND ts >= '2007-12-01' AND ts < '2026-07-01'
          GROUP BY upper(symbol), CAST(ts AS date)
        ), ranked AS (
          SELECT symbol, day, lo, hi,
                 row_number() OVER (
                   PARTITION BY symbol, date_trunc('month', day) ORDER BY day DESC
                 ) AS rank_in_month
          FROM daily
        )
        SELECT symbol, to_char(day, 'YYYY-MM') AS month, lo, hi
        FROM ranked WHERE rank_in_month=1 ORDER BY symbol, month
    """)
    engine = create_engine(database_url(), pool_pre_ping=True)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            rows = connection.execute(query, {"symbols": sorted(CANDIDATES)}).mappings().all()
        finally:
            transaction.rollback()
    output = {symbol: {} for symbol in CANDIDATES}
    for row in rows:
        lo, hi = float(row["lo"]), float(row["hi"])
        if not np.isclose(lo, hi, rtol=0, atol=1e-10):
            raise RuntimeError(f"same-date total-return values differ: {row['symbol']} {row['month']}")
        output[str(row["symbol"])][str(row["month"])] = lo
    return output


def translated_returns(months: list[str], levels: dict[str, dict[str, float]], fx: dict[str, float]) -> tuple[dict[str, np.ndarray], dict[str, dict]]:
    expected_levels = ["2007-12", *months]
    output: dict[str, np.ndarray] = {}
    sanity = {}
    for symbol, series in levels.items():
        missing = [month for month in expected_levels if month not in series or month not in fx]
        if missing:
            raise RuntimeError(f"candidate or FX months missing for {symbol}: {missing[:5]}")
        eur_levels = np.array([series[month] / fx[month] for month in expected_levels], dtype=float)
        values = eur_levels[1:] / eur_levels[:-1] - 1.0
        output[symbol] = values
        sanity[symbol] = {
            "observations": len(values),
            "first_month": months[0],
            "last_month": months[-1],
            "first_return": float(values[0]),
            "last_return": float(values[-1]),
            "minimum_return": float(np.min(values)),
            "maximum_return": float(np.max(values)),
            "negative_months": int(np.sum(values < 0)),
            "zero_months": int(np.sum(values == 0)),
            "positive_months": int(np.sum(values > 0)),
            "units": "decimal_monthly_EUR_total_return_proxy",
        }
    return output, sanity


def main() -> int:
    if any(path.exists() for path in (OUT_JSON, OUT_CSV, OUT_MD)):
        raise RuntimeError("one-shot frontier-shift output already exists")
    months, base_returns = read_base()
    if months[0] != START_MONTH or months[-1] != END_MONTH or len(months) != 222:
        raise RuntimeError("frozen common sample differs")
    candidate_returns, sanity = translated_returns(months, read_candidate_levels(), read_fx_monthly())
    frontier = json.loads(FRONTIER.read_text())["points"]
    cells = []
    base_metrics = {}
    for point, point_data in frontier.items():
        weights = {key: float(value) for key, value in point_data["weights"].items()}
        base_values = portfolio_returns(weights, base_returns)
        metrics = performance_metrics(base_values)
        base_metrics[point] = metrics
        for candidate, funding in CANDIDATES.items():
            for weight in WEIGHT_LADDER:
                if weight > weights[funding] + 1e-12:
                    continue
                raw_weights = substitute_weights(weights, candidate=candidate, funding_sleeve=funding, candidate_weight=weight)
                expanded_returns = {**base_returns, candidate: candidate_returns[candidate]}
                raw_values = portfolio_returns(raw_weights, expanded_returns)
                raw_metrics = performance_metrics(raw_values)
                matched = match_risk_with_cash(raw_weights, expanded_returns, float(metrics["annualized_volatility"]))
                matched_metrics = performance_metrics(matched["returns"])
                cell_disposition = disposition(metrics, matched_metrics, matched_status=str(matched["status"]))
                cells.append({
                    "risk_point": point,
                    "candidate": candidate,
                    "funding_sleeve": funding,
                    "candidate_weight": weight,
                    "base": metrics,
                    "raw_substitution": raw_metrics,
                    "matched_risk": {
                        **matched_metrics,
                        "status": matched["status"],
                        "multiplier": matched["multiplier"],
                        "volatility_difference": matched["volatility_difference"],
                        "turnover_from_raw": matched["turnover_from_raw"],
                        "weights": matched["weights"],
                    },
                    "changes_vs_base": {
                        "annualized_geometric_return": float(matched_metrics["annualized_geometric_return"]) - float(metrics["annualized_geometric_return"]),
                        "maximum_drawdown": float(matched_metrics["maximum_drawdown"]) - float(metrics["maximum_drawdown"]),
                        "monthly_expected_shortfall_5pct": float(matched_metrics["monthly_expected_shortfall_5pct"]) - float(metrics["monthly_expected_shortfall_5pct"]),
                    },
                    "disposition": cell_disposition,
                })
    priority = {"ADVANCE_EXACT_PRODUCT_DILIGENCE": 3, "ADVANCE_DEFENSIVE_ROLE_ONLY": 2, "NO_PROXY_FRONTIER_IMPROVEMENT": 1, "UNAVAILABLE_NOT_MATCHED_RISK": 0}
    summaries = {}
    for candidate in CANDIDATES:
        candidate_cells = [cell for cell in cells if cell["candidate"] == candidate]
        ordered = sorted(
            candidate_cells,
            key=lambda cell: (
                -priority[cell["disposition"]],
                -cell["changes_vs_base"]["annualized_geometric_return"],
                cell["candidate_weight"],
                cell["risk_point"],
            ),
        )
        summaries[candidate] = {
            "family_disposition": ordered[0]["disposition"],
            "due_diligence_priority_cell": {
                "risk_point": ordered[0]["risk_point"],
                "candidate_weight": ordered[0]["candidate_weight"],
                "changes_vs_base": ordered[0]["changes_vs_base"],
            },
            "cell_disposition_counts": {
                label: sum(cell["disposition"] == label for cell in candidate_cells)
                for label in priority
            },
            "interpretation": "priority_only_not_weight_or_portfolio_selection",
        }
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_b_proxy_frontier_shift_result_v1",
        "status": "COMPLETE_DISCOVERY_ONLY_NO_INSTRUMENT_OR_WEIGHT_ADMISSION",
        "sample": {"first_month": months[0], "last_month": months[-1], "observations": len(months)},
        "bindings": {
            "preregistration": sha(PREREG),
            "role_result": sha(ROLE_RESULT),
            "base_panel": sha(BASE_PANEL),
            "frontier": sha(FRONTIER),
            "fx": sha(FX),
        },
        "content_sanity": sanity,
        "base_metrics": base_metrics,
        "candidate_summaries": summaries,
        "cells": cells,
        "limitations": [
            "US_LISTED_PROXY_NOT_EXACT_EUR_UCITS_PRODUCT",
            "MODERN_SAMPLE_DOMINATED_BY_POST_GFC_ERA",
            "PROXY_NAV_COSTS_ONLY_NO_TRANSITION_TAX_OR_D3_COSTS",
            "MATCHED_RISK_SCALE_IS_COMPARISON_DEVICE_NOT_PROPOSED_PORTFOLIO",
            "NO_CURRENT_EXPECTED_RETURN_OR_ALPHA_INFERENCE",
        ],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    with OUT_CSV.open("w", newline="") as handle:
        fields = ["risk_point", "candidate", "candidate_weight", "disposition", "return_change", "drawdown_change", "tail_change", "matched_volatility_difference", "matched_multiplier"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for cell in cells:
            writer.writerow({
                "risk_point": cell["risk_point"], "candidate": cell["candidate"],
                "candidate_weight": cell["candidate_weight"], "disposition": cell["disposition"],
                "return_change": cell["changes_vs_base"]["annualized_geometric_return"],
                "drawdown_change": cell["changes_vs_base"]["maximum_drawdown"],
                "tail_change": cell["changes_vs_base"]["monthly_expected_shortfall_5pct"],
                "matched_volatility_difference": cell["matched_risk"]["volatility_difference"],
                "matched_multiplier": cell["matched_risk"]["multiplier"],
            })
    lines = [
        "# V15 Program B Proxy Frontier-Shift Result v1", "",
        "**Status:** complete discovery-only matched-risk proxy test; no product or weight admitted.", "",
        f"Sample: **{len(months)} monthly EUR observations, {months[0]} through {months[-1]}**.", "",
        "| Candidate | Family disposition | Priority cell | Return change | Drawdown change | Tail change |", "|---|---|---|---:|---:|---:|",
    ]
    for candidate, summary in summaries.items():
        best = summary["due_diligence_priority_cell"]
        changes = best["changes_vs_base"]
        lines.append(
            f"| `{candidate}` | `{summary['family_disposition']}` | {best['risk_point']} at {best['candidate_weight']:.0%} | "
            f"{changes['annualized_geometric_return']:+.2%} | {changes['maximum_drawdown']:+.2%} | {changes['monthly_expected_shortfall_5pct']:+.2%} |"
        )
    lines += [
        "", "## Boundary", "",
        "These are EUR-translated U.S. proxy results used only to prioritize exact-product research. The priority cell is not a recommended weight. Exact UCITS history, current forward assumptions, tax, transition costs, and D3 execution evidence remain unresolved.", "",
        "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]
    OUT_MD.write_text("\n".join(lines))
    print(json.dumps({candidate: summary["family_disposition"] for candidate, summary in summaries.items()}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
