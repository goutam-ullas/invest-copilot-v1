#!/usr/bin/env python3
"""Run a bounded, non-persisting full Lead Analyst research-quality audit."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
for key, value in dotenv_values(API_ROOT.parent / ".env").items():
    if value is not None:
        os.environ.setdefault(key, value)
sys.path.insert(0, str(API_ROOT))

from app.engines.analyst import _fetch_evidence  # noqa: E402
from app.engines.lead_analyst import LEAD_ANALYST_MAX_ITERATIONS, run_lead_analyst  # noqa: E402
from app.fund_policy.hf_research import sha256_bytes  # noqa: E402
from app.llm.registry import resolve_llm  # noqa: E402
from scripts.run_lead_analyst_batch import _build_rich_briefing  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v2" / "lead-analyst"


def serializable(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def audit(symbol: str, row: dict, result: dict, evidence_ids: list[int], elapsed: float) -> dict:
    required = ["view", "conviction_score", "thesis", "risks", "catalysts"]
    present = {field: result.get(field) not in (None, "", [], {}) for field in required}
    low, base, high = (number(result.get(key)) for key in ("target_low", "target_base", "target_high"))
    target_ordered = None if None in (low, base, high) else low <= base <= high
    citations = result.get("evidence_citations") or result.get("citations") or []
    methods = result.get("methodology_used") or []
    thesis = str(result.get("thesis") or "")
    price_match = re.search(r"\bat\s+\$([0-9][0-9,]*(?:\.[0-9]+)?)", thesis, re.I)
    thesis_price = float(price_match.group(1).replace(",", "")) if price_match else None
    input_price = number(row.get("price"))
    return {
        "symbol": symbol, "ok": not bool(result.get("error")) and result.get("ok") is not False,
        "error_category": type(result.get("error")).__name__ if result.get("error") else None,
        "required_field_presence": present, "required_field_completion_rate": sum(present.values()) / len(present),
        "target_ordered": target_ordered, "view": result.get("view"), "conviction_score": result.get("conviction_score"),
        "methodology_count": len(methods) if isinstance(methods, list) else 0,
        "citation_count": len(citations) if isinstance(citations, list) else 0,
        "input_evidence_document_count": len(evidence_ids), "input_evidence_document_ids": evidence_ids,
        "latency_seconds": elapsed, "price": input_price, "price_source": row.get("price_source"),
        "thesis_stated_price": thesis_price,
        "thesis_price_matches_input": None if thesis_price is None or not input_price else abs(thesis_price - input_price) / input_price <= 0.01,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="GOOGL,MSFT")
    args = parser.parse_args()
    symbols = [value.strip().upper() for value in args.symbols.split(",") if value.strip()]
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    database_url = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    engine = create_engine(str(database_url), connect_args={"connect_timeout": 10})
    resolved = resolve_llm("lead_analyst")
    results = []
    audits = []
    with engine.connect() as connection:
        for symbol in symbols:
            row = connection.execute(text("SELECT * FROM screen_results WHERE symbol=:symbol ORDER BY run_ts DESC LIMIT 1"), {"symbol": symbol}).mappings().first()
            if not row:
                raise RuntimeError(f"screen row unavailable for {symbol}")
            row = dict(row)
            row["screen_price"] = row.get("price")
            row["price_source"] = "SCREEN_RESULTS_FALLBACK"
            try:
                from app.data.market_data import fetch_price_snapshot
                snapshot = fetch_price_snapshot(symbol, region="us", max_stored_age_hours=4)
                if snapshot and getattr(snapshot, "price", None):
                    row["price"] = float(snapshot.price)
                    row["price_source"] = str(getattr(snapshot, "source", None) or "MARKET_DATA_SNAPSHOT")
            except Exception as exc:
                row["price_refresh_error"] = type(exc).__name__
            evidence = _fetch_evidence(symbol, row["run_ts"])
            evidence_context = "\n\n".join(
                f"[DOC {doc.get('id')} | {doc.get('doc_type')} | {doc.get('section')}] {str(doc.get('content') or '')[:2000]}"
                for doc in evidence[:5]
            )
            briefing = _build_rich_briefing(symbol, str(row.get("sector") or ""), float(row.get("price") or 0), float(row.get("market_cap") or 0), connection)
            t0 = time.monotonic()
            result = run_lead_analyst(
                symbol=symbol, quant_briefing_text=briefing, evidence_context=evidence_context,
                sector=row.get("sector"), price=number(row.get("price")), market_cap=number(row.get("market_cap")),
                conn=None, db_engine=engine, model_override=resolved.model,
            )
            elapsed = time.monotonic() - t0
            evidence_ids = [int(doc["id"]) for doc in evidence if doc.get("id") is not None]
            audits.append(audit(symbol, row, result, evidence_ids, elapsed))
            results.append({"symbol": symbol, "screen_row": {k: row.get(k) for k in ("run_ts", "sector", "price", "market_cap")}, "evidence_ids": evidence_ids, "result": result})
            partial = {"artifact": "hf_v2_lead_analyst_v2_partial", "predecessor_disposition": "V1_INVALID_TEST_HARNESS_STALE_SCREEN_PRICE", "created_at": datetime.now(timezone.utc).isoformat(), "resolved_model": resolved.to_dict(), "results": results, "audits": audits}
            (PRIVATE / "lead-analyst-v2-private.json").write_text(json.dumps(partial, sort_keys=True, separators=(",", ":"), default=serializable) + "\n")

    private_path = PRIVATE / "lead-analyst-v2-private.json"
    private_bytes = private_path.read_bytes()
    public = {
        "artifact": "hf_v2_lead_analyst_v2_result", "predecessor_disposition": "V1_INVALID_TEST_HARNESS_STALE_SCREEN_PRICE", "created_at": datetime.now(timezone.utc).isoformat(),
        "resolved_model": {"provider": resolved.provider, "model": resolved.model, "tier": resolved.tier, "source": resolved.source},
        "max_iterations": LEAD_ANALYST_MAX_ITERATIONS, "symbols": symbols, "audits": audits,
        "successful_runs": sum(x["ok"] for x in audits), "private_detail_sha256": sha256_bytes(private_bytes),
        "interpretation": "FULL_WORKFLOW_MECHANICAL_AND_OUTPUT_QUALITY_AUDIT_NOT_INVESTMENT_SKILL_EVIDENCE",
        "authority": {"supervised_research_evaluation": True, "autonomous_conclusions": False, "investment_alpha": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":"), default=serializable).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-v2-lead-analyst-v2-result-2026-08-18.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "successful_runs": public["successful_runs"], "audits": audits}, sort_keys=True))


if __name__ == "__main__":
    main()
