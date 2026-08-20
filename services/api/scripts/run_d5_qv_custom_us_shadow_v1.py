"""Execute the one-shot frozen E5 custom US QV historical shadow test."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
from datetime import date

from dotenv import dotenv_values
from sqlalchemy import create_engine

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.d5_qv_custom_us_shadow import (  # noqa: E402
    construct, dose_diagnostics, one_way_turnover, resolve, summarize,
)
from app.fund_policy.d5_qv_custom_us_shadow_data import build_anchor  # noqa: E402
from app.fund_policy.d5_qv_equity_etf_fidelity import score_qv_universe  # noqa: E402


PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d5-qv-custom-us-shadow-v1"
CLAIM = PRIVATE / ".claimed"
PRIVATE_RESULT = PRIVATE / "private-result.json"
PUBLIC = ROOT / "docs/fund/d5-qv-custom-us-shadow-result-v1-2026-08-18.json"
PREREG = ROOT / "docs/fund/d5-qv-custom-us-shadow-prereg-v1-2026-08-18.md"
AUTHORITY = {"research_only": True, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False}


def _canonical(payload) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _anchors() -> list[str]:
    rows = []
    for year in range(2005, date.today().year + 1):
        for month in (1, 4, 7, 10):
            anchor = date(year, month, 2)
            if (date.today() - anchor).days >= 100:
                rows.append(anchor.isoformat())
    return rows


def main() -> int:
    if PRIVATE_RESULT.exists() or PUBLIC.exists() or CLAIM.exists():
        raise RuntimeError("E5 one-shot has already been claimed or completed")
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PRIVATE, 0o700)
    os.mkdir(CLAIM, mode=0o700)
    database_url = dotenv_values(ROOT / "services/.env").get("NEON_CONN_STR")
    if not database_url:
        raise RuntimeError("NEON_CONN_STR is required")
    engine = create_engine(str(database_url), connect_args={"connect_timeout": 10})
    cells = {}
    for anchor in _anchors():
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                rows = build_anchor(connection, anchor)
            finally:
                transaction.rollback()
        scored = score_qv_universe(rows)
        weights = construct(scored)
        resolved = resolve(weights, {str(row["ticker"]): row for row in rows}) if weights else None
        if resolved:
            cells[anchor] = resolved
        print(f"completed {anchor}", flush=True)
    anchors = sorted(cells)
    if len(anchors) < 40:
        raise RuntimeError("insufficient resolved quarterly anchors")
    previous_candidate = previous_benchmark = None
    gross, costs, candidate_turnover, benchmark_turnover = [], [], [], []
    status_counts: dict[str, int] = {}
    candidate_nonfills = benchmark_nonfills = 0
    for anchor in anchors:
        item = cells[anchor]
        c_turn = one_way_turnover(previous_candidate, item["candidate_weights"])
        b_turn = one_way_turnover(previous_benchmark, item["benchmark_weights"])
        gross.append(item["gross_active_return"])
        costs.append((c_turn - b_turn) * 15 / 10_000)
        candidate_turnover.append(c_turn)
        benchmark_turnover.append(b_turn)
        candidate_nonfills += item["candidate_nonfill_count"]
        benchmark_nonfills += item["benchmark_nonfill_count"]
        for key, value in item["candidate_outcome_status_counts"].items():
            status_counts[key] = status_counts.get(key, 0) + value
        previous_candidate, previous_benchmark = item["candidate_weights"], item["benchmark_weights"]
    summary = summarize(gross, costs)
    net = summary.pop("net_active_series")
    private = {
        "schema_version": "1.0", "artifact": "d5_qv_custom_us_shadow_private_result",
        "anchors": anchors, "net_active_series": net, "gross_active_series": gross,
        "summary": summary, "mean_candidate_one_way_turnover": sum(candidate_turnover) / len(candidate_turnover),
        "mean_benchmark_one_way_turnover": sum(benchmark_turnover) / len(benchmark_turnover),
        "candidate_nonfill_count": candidate_nonfills, "benchmark_nonfill_count": benchmark_nonfills,
        "candidate_outcome_status_counts": status_counts,
        "prereg_sha256": hashlib.sha256(PREREG.read_bytes()).hexdigest(), "authority": AUTHORITY,
    }
    private_body = _canonical(private)
    PRIVATE_RESULT.write_bytes(private_body)
    os.chmod(PRIVATE_RESULT, 0o600)
    public = {
        "schema_version": "1.0", "artifact": "d5_qv_custom_us_shadow_public_result",
        "span": {"first": anchors[0], "last": anchors[-1], "quarterly_observations": len(anchors)},
        "summary": summary,
        "implementation": {
            "position_count": 50, "rebalance": "quarterly", "holding_days": 91,
            "mean_candidate_one_way_turnover": private["mean_candidate_one_way_turnover"],
            "mean_benchmark_one_way_turnover": private["mean_benchmark_one_way_turnover"],
            "candidate_nonfill_count": candidate_nonfills, "benchmark_nonfill_count": benchmark_nonfills,
            "candidate_outcome_status_counts": status_counts,
        },
        "content_sanity": {
            "first_3": net[:3], "last_3": net[-3:], "minimum": min(net), "maximum": max(net),
            "negative_count": sum(value < 0 for value in net), "zero_count": sum(value == 0 for value in net),
            "positive_count": sum(value > 0 for value in net),
            "units": "decimal quarterly active return after differential 15bp one-way turnover cost",
        },
        "dose_diagnostics": dose_diagnostics(net), "private_result_sha256": hashlib.sha256(private_body).hexdigest(),
        "prereg_sha256": private["prereg_sha256"],
        "claim_boundary": "US_PIT_CUSTOM_TOP50_DISCOVERY_NOT_ETF_PERFORMANCE_OR_CAPITAL_ADMISSION",
        "authority": AUTHORITY,
    }
    public["content_sha256"] = hashlib.sha256(_canonical(public)).hexdigest()
    PUBLIC.write_bytes(_canonical(public))
    print(json.dumps({"output": str(PUBLIC), "content_sha256": public["content_sha256"], "trades": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
