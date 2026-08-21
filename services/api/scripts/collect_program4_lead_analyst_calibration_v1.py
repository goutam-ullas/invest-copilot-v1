#!/usr/bin/env python3
"""Collect every valid pilot Lead Analyst output, including neutral."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.program4_lead_analyst_calibration import build_calibration_record  # noqa: E402
from app.fund_policy.program4_lead_analyst_forward_v2 import canonical_bytes, exclusive_write, sha256_bytes  # noqa: E402

CONTRACT = ROOT / "docs/fund/program4-lead-analyst-cost-discovery-v1-2026-08-19.md"
ACTIVATION = datetime(2026, 8, 19, 12, 7, 52, tzinfo=timezone.utc)


def _database_url() -> str:
    for key, value in dotenv_values(ROOT / "services/.env").items():
        if value is not None:
            os.environ.setdefault(key, value)
    value = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("owner database connection unavailable")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--legacy-v1", action="store_true")
    args = parser.parse_args()
    version = "v1" if args.legacy_v1 else "v2"
    private = ROOT / f"services/api/.fund-account-truth/pilot_project_owner_personal_fund/program4-lead-analyst-calibration-{version}"
    public = ROOT / f"docs/fund/program4-lead-analyst-calibration-status-{version}-2026-08-19.json"
    records = sorted((private / "records").glob("*.json")) if (private / "records").exists() else []
    cursor, previous = 0, None
    for path in records:
        raw = path.read_bytes()
        payload = json.loads(raw)
        if raw != canonical_bytes(payload) or payload.get("previous_record_sha256") != previous:
            raise RuntimeError("existing calibration chain differs")
        cursor = int(payload["source_row_id"])
        previous = sha256_bytes(raw)
    engine = create_engine(_database_url(), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(text("""
            SELECT ar.id, ar.run_ts, ar.created_at, ar.symbol, ar.region, ar.view,
                   ar.conviction, ar.model_version, ar.screener_run_ts,
                   ar.evidence_ids, ar.price_snapshot, ar.checklist_json,
                   st.permaticker
              FROM analyst_research ar
              LEFT JOIN LATERAL (
                    SELECT candidate.permaticker FROM sharadar_tickers candidate
                     WHERE candidate.ticker = ar.symbol
                     ORDER BY candidate.lastpricedate DESC NULLS LAST,
                              candidate.permaticker DESC LIMIT 1
              ) st ON TRUE
             WHERE ar.id > :cursor AND ar.run_ts >= :activation
               AND ar.model_version = 'lead_analyst:v1'
             ORDER BY ar.id
        """), {"cursor": cursor, "activation": ACTIVATION}).mappings().all()
        connection.rollback()
    contract_sha = sha256_bytes(CONTRACT.read_bytes())
    accepted = rejected = 0
    by_view: dict[str, int] = {}
    for row_mapping in rows:
        row = dict(row_mapping)
        record = build_calibration_record(
            row, contract_sha256=contract_sha,
            previous_record_sha256=previous,
        )
        body = canonical_bytes(record)
        exclusive_write(private / "records" / f"{int(row['id']):020d}.json", body)
        previous = sha256_bytes(body)
        cursor = int(row["id"])
        if record["status"].startswith("ACCEPTED"):
            accepted += 1
            view = str(record["signal"]["view"])
            by_view[view] = by_view.get(view, 0) + 1
        else:
            rejected += 1
    status = {
        "schema_version": "1.0" if args.legacy_v1 else "2.0",
        "artifact": "program4_lead_analyst_calibration_status",
        "as_of": datetime.now(timezone.utc).isoformat(),
        "activation": ACTIVATION.isoformat(),
        "contract_sha256": contract_sha,
        "rows_seen_this_run": len(rows),
        "accepted_this_run": accepted,
        "accepted_by_view_this_run": dict(sorted(by_view.items())),
        "rejected_this_run": rejected,
        "cursor_row_id": cursor,
        "chain_head_sha256": previous,
        "interpretation": "ALL_OUTPUT_CALIBRATION_INCLUDING_NEUTRAL_NOT_PORTFOLIO_AUTHORITY",
        "authority": {"research_only": True, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    pending = public.with_name(f".{public.name}.pending")
    pending.write_bytes(canonical_bytes(status))
    pending.replace(public)
    print(json.dumps(status, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
