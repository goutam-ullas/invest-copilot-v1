#!/usr/bin/env python3
"""Execute the two V20 QV confidence-closure measurements."""

from __future__ import annotations

import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OWNER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
OUTPUT = ROOT / "docs/fund/v20-qv-confidence-result-v1-2026-08-19.json"


def _anchors(first: str, maturity: date) -> list[str]:
    year, month = map(int, first.split("-"))
    result = []
    while True:
        anchor = date(year, month, 2)
        if anchor + timedelta(days=97) > maturity:
            return result
        result.append(anchor.isoformat())
        month += 3
        if month > 12:
            year, month = year + 1, month - 12


def _read(path: Path) -> dict[str, float]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["date"]: float(row["value"]) for row in csv.DictReader(handle) if row["value"] not in {"", "."}}


def _exact_us_diagnostic(connection) -> dict:
    from app.fund_policy.d5_qv_etf_outcomes import eur_levels, measure_pair, monthly_returns
    issuer = OWNER / "issuer-market-data"
    fx = _read(OWNER / "stage4-canonical-evidence-v1/DEXUSEU-standard-history-snapshot.csv")
    quality = _read(issuer / "equity-factor-ishares-usa-quality-history.csv")
    value = _read(issuer / "equity-factor-ishares-usa-value-history.csv")
    rows = connection.execute(text("""
        SELECT substr(CAST(ts AS text),1,10), close_tr
          FROM market_price_daily
         WHERE symbol='SPY' AND source='yfinance' AND close_tr IS NOT NULL
         ORDER BY ts
    """)).fetchall()
    spy = {}
    for day, level in rows:
        level = float(level)
        if day in spy and abs(spy[day] - level) > 1e-8:
            raise RuntimeError("conflicting same-day SPY total-return levels")
        spy[day] = level
    levels = {
        "left": eur_levels(quality, fx), "right": eur_levels(value, fx),
        "us_market": eur_levels(spy, fx),
    }
    panel = monthly_returns(levels)
    measured = measure_pair(panel["dates"], panel["left"], panel["right"], panel["us_market"])
    active = measured.pop("active_series")
    measured["benchmark"] = "SPY_US_TOTAL_RETURN_PROXY_IN_EUR"
    measured["status"] = "POST_RESULT_GEOGRAPHY_DIAGNOSTIC_REJECTION_ONLY"
    measured["content_sanity"] = {
        "first_3": active[:3], "last_3": active[-3:], "minimum": min(active), "maximum": max(active),
        "negative_count": sum(value < 0 for value in active),
        "positive_count": sum(value > 0 for value in active),
        "units": "decimal monthly active return",
    }
    return measured


def main(output: Path = OUTPUT, builder_name: str = "build_chunk") -> int:
    if output.exists():
        raise FileExistsError(output)
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.v20_qv_confidence import (
        attach_outcomes, construct_cap_weighted_arms, summarize_comparison,
    )
    from app.fund_policy import v20_qv_confidence_data

    build_chunk = getattr(v20_qv_confidence_data, builder_name)

    anchors = _anchors("2005-01", date.today())
    resolved = {}
    with get_engine().connect() as connection:
        exact = _exact_us_diagnostic(connection)
    for offset in range(0, len(anchors), 12):
        chunk = anchors[offset:offset + 12]
        with get_engine().connect() as connection:
            cells = build_chunk(connection, chunk)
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
        print(f"completed through {chunk[-1]}", flush=True)
    common = sorted(resolved)
    if len(common) < 60:
        raise RuntimeError("insufficient cap-weighted PIT QV observations")
    rows = [resolved[anchor] for anchor in common]
    cap_qv = summarize_comparison(rows, "qv_cap", "broad_cap")
    neutral_qv = summarize_comparison(rows, "qv_size_neutral", "broad_cap")
    premise = (
        "PRESERVE_BROAD_QV_PREMISE"
        if cap_qv["falsification_passed"] and neutral_qv["falsification_passed"]
        else "QV_PREMISE_NOT_CLOSED_AGAINST_CAP_AND_SIZE_CONTROLS"
    )
    product = (
        "REJECT_QDVB_QDVI_AS_CURRENT_QV_IMPLEMENTATION"
        if exact["annualized_active_return"] <= 0 or exact["first_half_annualized_active_return"] <= 0
        else "PRESERVE_QDVB_QDVI_FOR_FORWARD_EVIDENCE"
    )
    payload = {
        "schema_version": "1.0", "artifact": "v20_qv_confidence_result",
        "as_of_date": "2026-08-19", "pit_span": f"{common[0]}..{common[-1]}",
        "pit_observations": len(common),
        "pit_universe": {
            "builder": builder_name,
            "categories": (
                ["Domestic Common Stock", "Domestic Common Stock Primary Class"]
                if builder_name == "build_domestic_chunk" else ["all stored Sharadar equity categories"]
            ),
            "metadata_timing": "current static security-type label; delisted securities retained",
        },
        "pit_comparisons": {
            "cap_weighted_qv_vs_cap_weighted_market": cap_qv,
            "size_neutral_qv_vs_cap_weighted_market": neutral_qv,
        },
        "exact_product_us_relative_diagnostic": exact,
        "disposition": {"factor_premise": premise, "current_etf_pair": product},
        "limitations": [
            "PIT universe requires complete QV and momentum inputs and is not a float-adjusted index reconstruction.",
            "Historical sector classifications are unavailable, so sector neutrality is not claimed.",
            "SPY is a US research proxy, not the exact QDVB/QDVI benchmark index or a UCITS implementation.",
            "The US-relative exact-product diagnostic was motivated after seeing the SPYI result and cannot admit the product.",
        ],
        "authority": {"research_only": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
