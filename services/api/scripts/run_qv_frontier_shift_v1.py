#!/usr/bin/env python3
"""Reconstruct EUR QV paths and run construction-level R10/R12/R14 dose tests."""

from __future__ import annotations

import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
PUBLIC = ROOT / "docs/fund/qv-frontier-shift-result-v1-2026-08-22.json"
PRIVATE = OWNER / "qv-frontier-shift-v1/private-paths-v1.json"
SOURCE_RESULT = ROOT / "docs/fund/v20-qv-confidence-result-v3-2026-08-19.json"

WEIGHTS = {
    "R10": {
        "global_equity": 0.5409090909090909,
        "nominal_bonds": 0.17727272727272728,
        "inflation_linked_bonds": 0.07727272727272727,
        "gold": 0.07727272727272727,
        "broad_commodities": 0.05,
        "cash": 0.07727272727272727,
    },
    "R12": {
        "global_equity": 0.675,
        "nominal_bonds": 0.14166666666666666,
        "inflation_linked_bonds": 0.041666666666666664,
        "gold": 0.05,
        "broad_commodities": 0.041666666666666664,
        "cash": 0.05,
    },
    "R14": {
        "global_equity": 0.775,
        "nominal_bonds": 0.10833333333333334,
        "inflation_linked_bonds": 0.008333333333333333,
        "gold": 0.05,
        "broad_commodities": 0.008333333333333333,
        "cash": 0.05,
    },
}

COLUMNS = {
    "global_equity": "return_global_equity",
    "nominal_bonds": "return_nominal_government_bonds",
    "inflation_linked_bonds": "return_inflation_linked_bonds",
    "gold": "return_gold",
    "broad_commodities": "return_broad_commodities",
    "cash": "return_cash",
}


def anchors(first: str, maturity: date) -> list[str]:
    year, month = map(int, first.split("-"))
    output = []
    while True:
        anchor = date(year, month, 2)
        if anchor + timedelta(days=97) > maturity:
            return output
        output.append(anchor.isoformat())
        month += 3
        if month > 12:
            year, month = year + 1, month - 12


def read_series(path: Path) -> dict[str, float]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            row["date"]: float(row["value"])
            for row in csv.DictReader(handle)
            if row["value"] not in {"", "."}
        }


def read_monthly_panel() -> dict[str, dict[str, float]]:
    path = OWNER / "strategic-outcomes/exact-core-monthly-eur-v2.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            row["month"]: {asset: float(row[column]) for asset, column in COLUMNS.items()}
            for row in csv.DictReader(handle)
        }


def quarter_months(anchor: str) -> list[str]:
    start = date.fromisoformat(anchor)
    output = []
    year, month = start.year, start.month
    for _ in range(3):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return output


def main() -> int:
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.d5_factor_satellite_f2a_us_pit import one_way_turnover
    from app.fund_policy.qv_frontier_shift_v1 import (
        compound,
        metrics,
        net_arm_return,
        portfolio_fx_dates,
        risk_match_to_base,
        usd_return_to_eur,
    )
    from app.fund_policy.v20_qv_confidence import attach_outcomes, construct_cap_weighted_arms, summarize_comparison
    from app.fund_policy.v20_qv_confidence_data import build_domestic_chunk

    if PUBLIC.exists():
        raise FileExistsError("QV frontier-shift public output already exists")

    fx = read_series(OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv")
    monthly = read_monthly_panel()
    source = json.loads(SOURCE_RESULT.read_text(encoding="utf-8"))
    expected_active = source["pit_comparisons"]["size_neutral_qv_vs_cap_weighted_market"]
    if PRIVATE.exists():
        private_rows = json.loads(PRIVATE.read_text(encoding="utf-8"))["rows"]
        common = [row["anchor"] for row in private_rows]
        check_gap = 0.0
    else:
        resolved = {}
        all_anchors = anchors("2005-01", date.today())
        for offset in range(0, len(all_anchors), 12):
            chunk = all_anchors[offset:offset + 12]
            with get_engine().connect() as connection:
                cells = build_domestic_chunk(connection, chunk)
            for anchor in chunk:
                raw = cells[anchor]
                arms = construct_cap_weighted_arms(raw)
                if arms is None:
                    continue
                outcomes = {str(row["ticker"]): row.get("realized") for row in raw}
                fills = {str(row["ticker"]) for row in raw if row.get("execution_eligible") is True}
                attached = attach_outcomes(arms, outcomes, fills)
                if attached is not None:
                    resolved[anchor] = attached
            print(f"QV reconstruction completed through {chunk[-1]}", flush=True)

        common = sorted(resolved)
        rows = [resolved[anchor] for anchor in common]
        reconstructed_active = summarize_comparison(rows, "qv_size_neutral", "broad_cap")
        check_gap = reconstructed_active["annualized_active_return"] - expected_active["annualized_active_return"]
        if abs(check_gap) > 1e-12 or len(common) != source["pit_observations"]:
            raise RuntimeError("reconstructed QV evidence does not match the admitted V3 summary")

        prior = {"broad_cap": None, "qv_size_neutral": None}
        private_rows = []
        for anchor in common:
            arm = resolved[anchor]
            fx_contract = portfolio_fx_dates(anchor, fx)
            row = {"anchor": anchor, "fx_contract": fx_contract, "arms": {}}
            for name, fee in (("broad_cap", 0.0), ("qv_size_neutral", 15.0)):
                current = arm[name]
                turnover = one_way_turnover(prior[name], current["weights"])
                usd_net = net_arm_return(current["return"], turnover, annual_fee_bps=fee)
                eur_net = usd_return_to_eur(
                    usd_net,
                    float(fx_contract["usd_per_eur_entry"]),
                    float(fx_contract["usd_per_eur_exit"]),
                )
                row["arms"][name] = {
                    "gross_usd_return": current["return"],
                    "turnover": turnover,
                    "net_usd_return": usd_net,
                    "net_eur_return": eur_net,
                    "position_count": current["position_count"],
                }
                prior[name] = current["weights"]
            row["active_eur_return"] = (
                row["arms"]["qv_size_neutral"]["net_eur_return"]
                - row["arms"]["broad_cap"]["net_eur_return"]
            )
            private_rows.append(row)

    eligible = [row for row in private_rows if row["anchor"][:7] >= "2012-10"]
    base_paths: dict[str, list[float]] = {point: [] for point in WEIGHTS}
    cash_path: list[float] = []
    used_rows = []
    for row in eligible:
        months = quarter_months(row["anchor"])
        if any(month not in monthly for month in months):
            continue
        cash_path.append(compound([monthly[month]["cash"] for month in months]))
        for point, weights in WEIGHTS.items():
            month_returns = [
                sum(weights[asset] * monthly[month][asset] for asset in weights)
                for month in months
            ]
            base_paths[point].append(compound(month_returns))
        used_rows.append(row)

    if len(used_rows) < 40:
        raise RuntimeError("insufficient common EUR QV/frontier observations")

    broad_eur = [row["arms"]["broad_cap"]["net_eur_return"] for row in used_rows]
    qv_eur = [row["arms"]["qv_size_neutral"]["net_eur_return"] for row in used_rows]
    absolute_eur_metrics = {
        "eligible_cap_weighted_market": metrics(broad_eur, cash_path),
        "size_controlled_qv": metrics(qv_eur, cash_path),
    }
    absolute_eur_metrics["size_controlled_qv_delta"] = {
        key: absolute_eur_metrics["size_controlled_qv"][key] - absolute_eur_metrics["eligible_cap_weighted_market"][key]
        for key in absolute_eur_metrics["size_controlled_qv"]
    }

    doses = (0.05, 0.10, 0.15, 0.20, 0.30, 0.50)
    tests = {}
    for point, base in base_paths.items():
        base_metrics = metrics(base, cash_path)
        point_tests = {}
        for dose in doses:
            raw = [
                base_return + WEIGHTS[point]["global_equity"] * dose * row["active_eur_return"]
                for base_return, row in zip(base, used_rows, strict=True)
            ]
            unmatched = metrics(raw, cash_path)
            matched_path, match = risk_match_to_base(raw, cash_path, base_metrics["annualized_volatility"])
            point_tests[f"{int(dose * 100)}pct_of_equity"] = {
                "dose_of_equity_sleeve": dose,
                "dose_of_total_nav": dose * WEIGHTS[point]["global_equity"],
                "unmatched": unmatched,
                "unmatched_delta": {key: unmatched[key] - base_metrics[key] for key in unmatched},
                "risk_match": match,
                "risk_matched_metrics": metrics(matched_path, cash_path) if matched_path is not None else None,
            }
        tests[point] = {"base_metrics": base_metrics, "doses": point_tests}

    PRIVATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    PRIVATE.write_text(json.dumps({"rows": private_rows}, sort_keys=True, separators=(",", ":")) + "\n", encoding="ascii")
    payload = {
        "artifact": "qv_frontier_shift_result_v1",
        "as_of_date": "2026-08-22",
        "status": "CONSTRUCTION_LEVEL_FRONTIER_SHIFT_COMPLETE_PRODUCT_BINDING_OPEN",
        "source_reconciliation": {
            "source_artifact": str(SOURCE_RESULT.relative_to(ROOT)),
            "observations": len(common),
            "annualized_active_return_gap": check_gap,
            "status": "EXACT_MATCH",
        },
        "measurement": {
            "common_span": f"{used_rows[0]['anchor']}..{used_rows[-1]['anchor']}",
            "quarterly_observations": len(used_rows),
            "currency": "EUR",
            "cash_benchmark": "EUR cash from exact-core-monthly-eur-v2",
            "fx_convention": "portfolio-level next-FRED-observation after anchor+1 day to prior observation at entry+90 days",
            "portfolio_adapter": "base quarterly return plus equity_weight times dose times size-controlled-QV active EUR return",
            "risk_match": "unlevered blend of candidate excess return with EUR cash; infeasible if scale above one",
        },
        "absolute_eur_metrics": absolute_eur_metrics,
        "frontier_shift_tests": tests,
        "disposition": {
            "historical_construction": "MEASURED",
            "investable_product": "OPEN_NO_EXACT_DIVERSIFIED_PRODUCT_OR_REPLICATION_COST_BINDING",
            "candidate_admission": False,
        },
        "limitations": [
            "The QV construction is a PIT research portfolio, not an identified UCITS fund or approved direct-index implementation.",
            "The portfolio-level FX convention does not convert every constituent on its exact security-specific fill and mark date.",
            "The quarterly active overlay is applied linearly to monthly-rebalanced base frontier returns.",
            "The common sample begins in late 2012 and is not independent of the earlier QV discovery process.",
        ],
        "authority": {
            "research_only": True,
            "selection": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
