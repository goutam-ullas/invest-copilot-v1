#!/usr/bin/env python3
"""Execute one bounded US PIT size-versus-QV decomposition."""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))
OUTPUT = ROOT / "docs/fund/v19-qv-size-completion-result-v1-2026-08-18.json"
COMPARISONS = {
    "size_only_vs_broad": ("size_only", "broad_equal", 10.0),
    "broad_qv_vs_broad": ("broad_qv", "broad_equal", 5.0),
    "qv_within_small_vs_size_only": ("size_conditioned_qv", "size_only", 25.0),
    "size_conditioned_qv_vs_broad_qv": ("size_conditioned_qv", "broad_qv", 20.0),
}


def _anchors(first: str, maturity: date) -> list[str]:
    year, month = map(int, first.split("-"))
    values = []
    while True:
        anchor = date(year, month, 2)
        if anchor + timedelta(days=37) > maturity:
            return values
        values.append(anchor.isoformat())
        month += 3
        if month > 12:
            year, month = year + 1, month - 12


def main() -> int:
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.db import get_engine
    from app.fund_policy.d5_factor_satellite_f2a_us_pit import one_way_turnover
    from app.fund_policy.v19_qv_size_completion import (
        attach_arm_outcomes, construct_arms, score_with_size, summarize_active,
    )
    from app.fund_policy.v19_qv_size_data import build_chunk

    detail = {name: {} for name in COMPARISONS}
    counts = {}
    anchors = _anchors("2005-01", date.today())
    for offset in range(0, len(anchors), 12):
        chunk = anchors[offset:offset + 12]
        with get_engine().connect() as connection:
            cells = build_chunk(connection, chunk)
        for anchor in chunk:
            raw = cells[anchor]
            scored = score_with_size(raw)
            arms = construct_arms(scored)
            if arms is None:
                continue
            outcomes = {str(row["ticker"]): row.get("realized") for row in raw}
            fills = {str(row["ticker"]) for row in raw if row.get("execution_eligible") is True}
            resolved = attach_arm_outcomes(arms, outcomes, fills)
            if resolved is None:
                continue
            counts[anchor] = {name: len(value["weights"]) for name, value in resolved.items()}
            for name, (candidate, comparator, _) in COMPARISONS.items():
                detail[name][anchor] = {
                    "gross": resolved[candidate]["return"] - resolved[comparator]["return"],
                    "candidate": resolved[candidate]["weights"],
                    "comparator": resolved[comparator]["weights"],
                }
        print(f"completed through {chunk[-1]}", flush=True)

    common = sorted(set.intersection(*(set(rows) for rows in detail.values())))
    if len(common) < 60:
        raise RuntimeError("insufficient common PIT size/QV evidence")
    results = {}
    for name, (_, _, fee_bps) in COMPARISONS.items():
        previous_candidate = previous_comparator = None
        gross, turnover = [], []
        for anchor in common:
            row = detail[name][anchor]
            gross.append(row["gross"])
            candidate_turnover = one_way_turnover(previous_candidate, row["candidate"])
            comparator_turnover = one_way_turnover(previous_comparator, row["comparator"])
            turnover.append(candidate_turnover - comparator_turnover)
            previous_candidate, previous_comparator = row["candidate"], row["comparator"]
        results[name] = {
            **summarize_active(gross, turnover, fee_bps=fee_bps, periods_per_year=4),
            "fee_differential_bps": fee_bps,
            "turnover_cost_bps": 30.0,
        }
    sample_counts = [counts[anchor] for anchor in common]
    payload = {
        "schema_version": "1.0", "artifact": "v19_qv_size_completion_result",
        "as_of_date": "2026-08-18", "span": f"{common[0]}..{common[-1]}",
        "common_month_count": len(common), "comparisons": results,
        "mean_position_counts": {
            arm: sum(row[arm] for row in sample_counts) / len(sample_counts)
            for arm in sample_counts[0]
        },
        "construction": {
            "size_definition": "bottom half of PIT eligible universe by filing-known shares times contemporaneous raw close",
            "qv_definition": "top tercile of equal-weight standardized quality and value composite",
            "rebalance": "quarterly", "outcome": "next-session fill to approximately 90 calendar days",
            "survivorship": "delist terminal marks included; unresolved post-fill names conservatively assigned total loss",
        },
        "interpretation_rule": "QV is size-independent only if qv_within_small_vs_size_only passes; size earns a separate premise only if size_only_vs_broad passes.",
        "limitations": [
            "The broad comparator is the equal-weight QV-eligible US universe, not a cap-weighted market index or exact ETF.",
            "The size arm is the lower half of that same eligible universe; it does not by itself settle an exact small-cap ETF decision.",
            "This is factor-class reconstruction, not QDVB, QDVI, AVWS, or SPYI product performance.",
            "Historical evidence cannot select a dose or replace prospective exact-product evidence.",
        ],
        "authority": {"research_only": True, "candidate_admission": False, "dose_selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
