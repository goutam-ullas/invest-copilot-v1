#!/usr/bin/env python3
"""Build deterministic shadow views from sealed Program 4 pilot observations."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.program4_lead_analyst_derived_view import AUTHORITY, derive_shadow_view  # noqa: E402
from app.fund_policy.program4_lead_analyst_forward_v2 import canonical_bytes, exclusive_write, sha256_bytes  # noqa: E402

CALIBRATION = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/program4-lead-analyst-calibration-v2/records"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/program4-lead-analyst-derived-shadow-v1"
PUBLIC = ROOT / "docs/fund/program4-lead-analyst-derived-shadow-result-v1-2026-08-19.json"


def _database_url() -> str:
    for key, value in dotenv_values(ROOT / "services/.env").items():
        if value is not None:
            os.environ.setdefault(key, value)
    value = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("owner database connection unavailable")
    return value


def main() -> int:
    sources = []
    for path in sorted(CALIBRATION.glob("*.json")):
        raw = path.read_bytes()
        payload = json.loads(raw)
        if not str(payload.get("status") or "").startswith("ACCEPTED"):
            continue
        sources.append((int(payload["source_row_id"]), sha256_bytes(raw)))
    if not sources:
        raise RuntimeError("no accepted calibration observations")
    ids = [row_id for row_id, _ in sources]
    engine = create_engine(_database_url(), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(text("""
            SELECT id, run_ts, symbol, view, model_version,
                   target_range, price_snapshot
              FROM analyst_research
             WHERE id = ANY(:ids) AND model_version = 'lead_analyst:v1'
             ORDER BY id
        """), {"ids": ids}).mappings().all()
        connection.rollback()
    by_id = {int(row["id"]): dict(row) for row in rows}
    outputs = []
    for row_id, calibration_sha in sources:
        row = by_id.get(row_id)
        if row is None:
            raise RuntimeError(f"sealed source row missing: {row_id}")
        for key in ("target_range", "price_snapshot"):
            if isinstance(row.get(key), str):
                row[key] = json.loads(row[key])
        result = derive_shadow_view(row)
        record = {
            "schema_version": "1.0",
            "artifact": "program4_lead_analyst_derived_shadow_record",
            **result,
            "source_calibration_record_sha256": calibration_sha,
            "interpretation": "DETERMINISTIC_RESEARCH_SHADOW_NOT_ORIGINAL_MODEL_VIEW",
        }
        body = canonical_bytes(record)
        output = PRIVATE / "records" / f"{row_id:020d}.json"
        if output.exists():
            if output.read_bytes() != body:
                raise RuntimeError(f"existing shadow record differs: {row_id}")
        else:
            exclusive_write(output, body)
        outputs.append({**result, "record_sha256": sha256_bytes(body)})
    public = {
        "schema_version": "1.0",
        "artifact": "program4_lead_analyst_derived_shadow_result",
        "rows": outputs,
        "directional_shadow_count": sum(row["derived_view"] != "NEUTRAL" for row in outputs),
        "view_disagreement_count": sum(row["view_disagreement"] for row in outputs),
        "interpretation": "SHADOW_RECLASSIFICATION_ONLY_NO_MODEL_RERUN_OR_PORTFOLIO_AUTHORITY",
        "authority": dict(AUTHORITY),
    }
    pending = PUBLIC.with_name(f".{PUBLIC.name}.pending")
    pending.write_bytes(canonical_bytes(public))
    pending.replace(PUBLIC)
    print(json.dumps(public, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
