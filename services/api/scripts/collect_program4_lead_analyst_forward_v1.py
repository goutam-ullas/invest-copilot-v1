"""Collect new post-activation Lead Analyst rows into a private paper registry."""

from __future__ import annotations

import json
import os
import pathlib
import sys
from datetime import datetime, timezone

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.program4_lead_analyst_forward import (  # noqa: E402
    ACTIVATION, AUTHORITY, build_record, canonical_bytes, exclusive_write,
    sha256_bytes,
)


ROOT = pathlib.Path(__file__).resolve().parents[3]
DECLARATION = ROOT / "docs/fund/program4-lead-analyst-forward-declaration-v1-2026-08-18.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/program4-lead-analyst-forward-v1"
PUBLIC = ROOT / "docs/fund/program4-lead-analyst-forward-status-v1-2026-08-18.json"


def _load_env() -> str:
    for key, value in dotenv_values(ROOT / "services/.env").items():
        if value is not None:
            os.environ.setdefault(key, value)
    value = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("owner database connection unavailable")
    return value


def _existing_head() -> tuple[int, str | None]:
    records = sorted((PRIVATE / "records").glob("*.json")) if (PRIVATE / "records").exists() else []
    cursor, previous = 0, None
    for path in records:
        raw = path.read_bytes()
        payload = json.loads(raw)
        if raw != canonical_bytes(payload):
            raise RuntimeError("existing record is not canonical")
        if payload.get("previous_record_sha256") != previous:
            raise RuntimeError("existing record chain differs")
        cursor = int(payload["source_row_id"])
        if path.name != f"{cursor:020d}.json":
            raise RuntimeError("existing record filename differs")
        previous = sha256_bytes(raw)
    return cursor, previous


def main() -> int:
    declaration_raw = DECLARATION.read_bytes()
    declaration_sha = sha256_bytes(declaration_raw)
    cursor, previous = _existing_head()
    engine = create_engine(_load_env(), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(text("""
            SELECT ar.id, ar.run_ts, ar.symbol, ar.region, ar.view,
                   ar.conviction, ar.model_version, ar.screener_run_ts,
                   ar.evidence_ids, ar.price_snapshot, ar.checklist_json,
                   st.permaticker
              FROM analyst_research ar
              LEFT JOIN LATERAL (
                    SELECT candidate.permaticker
                      FROM sharadar_tickers candidate
                     WHERE candidate.ticker = ar.symbol
                     ORDER BY candidate.lastpricedate DESC NULLS LAST,
                              candidate.permaticker DESC
                     LIMIT 1
              ) st ON TRUE
             WHERE ar.id > :cursor AND ar.run_ts >= :activation
             ORDER BY ar.id
        """), {"cursor": cursor, "activation": ACTIVATION}).mappings().all()
        connection.rollback()
    accepted = rejected = 0
    for raw_row in rows:
        row = dict(raw_row)
        record = build_record(
            row, declaration_sha256=declaration_sha,
            previous_record_sha256=previous,
        )
        body = canonical_bytes(record)
        exclusive_write(PRIVATE / "records" / f"{int(row['id']):020d}.json", body)
        previous = sha256_bytes(body)
        cursor = int(row["id"])
        if record["status"] == "ACCEPTED_SIGNAL":
            accepted += 1
        else:
            rejected += 1
    status = {
        "schema_version": "1.0",
        "artifact": "program4_lead_analyst_forward_status",
        "as_of": datetime.now(timezone.utc).isoformat(),
        "activation": ACTIVATION.isoformat(),
        "declaration_sha256": declaration_sha,
        "rows_seen_this_run": len(rows),
        "accepted_this_run": accepted,
        "rejected_this_run": rejected,
        "cursor_row_id": cursor,
        "chain_head_sha256": previous,
        "interpretation": "FORWARD_SIGNAL_CAPTURE_ONLY_NOT_GATE2_PORTFOLIO_OR_SKILL_EVIDENCE",
        "authority": AUTHORITY,
    }
    body = canonical_bytes(status)
    if PUBLIC.exists():
        PUBLIC.unlink()
    PUBLIC.write_bytes(body)
    print(json.dumps(status, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
