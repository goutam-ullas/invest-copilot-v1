#!/usr/bin/env python3
"""Run at most one bounded Program 4 Lead Analyst research issuance."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

from dotenv import dotenv_values
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.db import get_engine  # noqa: E402
from app.engines.analyst import run_analyst_latest  # noqa: E402
from app.fund_policy.program4_lead_analyst_forward_v2 import canonical_bytes, exclusive_write, sha256_bytes  # noqa: E402
from app.fund_policy.program4_lead_analyst_issuance import event_candidates, issuance_decision, validate_policy  # noqa: E402
from app.integrations.llm_usage import ensure_tracking_for_standalone_run  # noqa: E402

CONFIG = ROOT / "services/api/config/program4_lead_analyst_issuance_v1.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/program4-lead-analyst-issuance-v1"


def _load_env() -> None:
    for key, value in dotenv_values(ROOT / "services/.env").items():
        if value is not None:
            os.environ.setdefault(key, value)


def _month_prefix(now: datetime) -> str:
    return now.strftime("%Y-%m")


def _attempt_state(now: datetime) -> tuple[int, int, set[str]]:
    paths = list((PRIVATE / "attempts").glob("*.json"))
    month = _month_prefix(now)
    attempted_keys = set()
    monthly = 0
    for path in paths:
        payload = json.loads(path.read_bytes())
        monthly += int(str(payload.get("created_at") or "").startswith(month))
        if payload.get("evidence_event_key"):
            attempted_keys.add(str(payload["evidence_event_key"]))
    return monthly, len(paths), attempted_keys


def _measured_program_month_cost(now: datetime) -> float:
    month = _month_prefix(now)
    total = 0.0
    for path in (PRIVATE / "results").glob("*.json"):
        payload = json.loads(path.read_bytes())
        if str(payload.get("completed_at") or "").startswith(month):
            total += float(payload.get("measured_cost_usd") or 0)
    return total


def _candidate_states(symbols: list[str]) -> list[dict]:
    with get_engine().connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(text("""
            SELECT requested.symbol,
                   (SELECT max(COALESCE(d.ingested_at, d.published_at))
                      FROM company_docs d WHERE d.symbol = requested.symbol) AS latest_doc_ingested_at,
                   (SELECT max(COALESCE(f.ingested_at, f.filed))
                      FROM company_facts f WHERE f.symbol = requested.symbol) AS latest_fact_ingested_at,
                   (SELECT max(a.run_ts) FROM analyst_research a
                     WHERE a.symbol = requested.symbol
                       AND a.model_version = 'lead_analyst:v1') AS latest_lead_analyst_run_ts
              FROM unnest(CAST(:symbols AS text[])) requested(symbol)
        """), {"symbols": symbols}).mappings().all()
        connection.rollback()
    return [
        {key: (value.isoformat() if isinstance(value, datetime) else value) for key, value in dict(row).items()}
        for row in rows
    ]


def _usage_watermark() -> int:
    with get_engine().connect() as connection:
        return int(connection.execute(text("SELECT COALESCE(max(id), 0) FROM llm_usage")).scalar() or 0)


def _usage_since(watermark: int) -> dict:
    with get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT count(*) AS calls, COALESCE(sum(estimated_cost_usd), 0) AS cost,
                   COALESCE(sum(input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens), 0) AS tokens
              FROM llm_usage WHERE id > :watermark
        """), {"watermark": watermark}).mappings().one()
    return {"calls": int(row["calls"]), "cost": float(row["cost"]), "tokens": int(row["tokens"])}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="inspect event eligibility without model calls")
    args = parser.parse_args()
    _load_env()
    policy_raw = CONFIG.read_bytes()
    policy = validate_policy(json.loads(policy_raw))
    now = datetime.now(timezone.utc)
    attempts, total_attempts, attempted_keys = _attempt_state(now)
    measured_cost = _measured_program_month_cost(now)
    states = _candidate_states(policy["fixed_symbol_universe"])
    eligible, rejected = event_candidates(policy, states, attempted_keys)
    if args.dry_run:
        print(json.dumps({
            "status": "DRY_RUN_NO_MODEL_CALL", "policy_enabled": policy["enabled"],
            "eligible": eligible, "rejected": rejected,
            "attempts_this_month": attempts, "total_attempts": total_attempts,
            "measured_program_cost_this_month_usd": measured_cost,
        }, sort_keys=True))
        return 0
    external = os.getenv("PROGRAM4_PAID_ISSUANCE_AUTHORIZED", "").lower() in {"1", "true", "yes"}
    allowed, reason = issuance_decision(
        policy, external_authority=external, attempts_this_month=attempts,
        total_attempts=total_attempts,
        measured_program_cost_this_month_usd=measured_cost,
    )
    if not allowed:
        print(json.dumps({"status": "NO_MODEL_CALL", "reason": reason,
                          "attempts_this_month": attempts, "total_attempts": total_attempts,
                          "measured_program_cost_this_month_usd": measured_cost}, sort_keys=True))
        return 0
    if not eligible:
        print(json.dumps({"status": "NO_MODEL_CALL", "reason": "NO_NEW_SOURCE_COMPLETE_EVIDENCE_EVENT",
                          "rejected": rejected}, sort_keys=True))
        return 0
    if not ensure_tracking_for_standalone_run("program4 bounded issuance"):
        raise RuntimeError("usage meter unavailable; paid issuance refused")
    if policy["enforce_server_derived_view"] is not True:
        raise RuntimeError("server-derived view enforcement missing")
    os.environ["LA_RECONCILE_VERDICT"] = "1"
    candidate = eligible[0]
    symbol = candidate["symbol"]
    attempt_id = f"{_month_prefix(now)}-{attempts + 1:02d}-{now.strftime('%Y%m%dT%H%M%SZ')}"
    marker = {
        "schema_version": "1.0", "artifact": "program4_paid_issuance_attempt",
        "attempt_id": attempt_id, "created_at": now.isoformat(), "symbol": symbol,
        "evidence_event_key": candidate["evidence_event_key"],
        "evidence_state": {key: value for key, value in candidate.items() if key != "evidence_event_key"},
        "server_derived_view_enforced": True,
        "policy_sha256": sha256_bytes(policy_raw), "status": "ATTEMPT_RESERVED_BEFORE_MODEL_CALL",
        "authority": policy["authority"],
    }
    marker_body = canonical_bytes(marker)
    exclusive_write(PRIVATE / "attempts" / f"{attempt_id}.json", marker_body)
    usage_watermark = _usage_watermark()
    result = run_analyst_latest(
        symbols_override=[symbol], region="us", process_limit=1,
        model_version_override=policy["source_model_version"], persist_outputs=True,
    )
    usage = _usage_since(usage_watermark)
    completed = {
        "schema_version": "1.0", "artifact": "program4_paid_issuance_result",
        "attempt_id": attempt_id, "completed_at": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol, "attempt_marker_sha256": sha256_bytes(marker_body),
        "measured_cost_usd": usage["cost"], "measured_llm_calls": usage["calls"],
        "measured_tokens": usage["tokens"],
        "usage_meter_scope": "ALL_LLM_USAGE_ROWS_CREATED_AFTER_PROCESS_WATERMARK",
        "result": result, "authority": policy["authority"],
    }
    exclusive_write(PRIVATE / "results" / f"{attempt_id}.json", canonical_bytes(completed))
    print(json.dumps({"status": "ATTEMPT_COMPLETE", "attempt_id": attempt_id,
                      "symbol": symbol, "ok": bool(result.get("ok")),
                      "measured_cost_usd": usage["cost"]}, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
