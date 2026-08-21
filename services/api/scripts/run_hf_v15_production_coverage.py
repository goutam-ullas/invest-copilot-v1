#!/usr/bin/env python3
"""Measure non-query-specific production evidence coverage on V15 gold docs."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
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
from app.fund_policy.hf_research import sha256_bytes  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-production-evidence-coverage-2026-08-18.json"


def main() -> None:
    raw = (PRIVATE / "hard-benchmark-v1.json").read_bytes()
    benchmark = json.loads(raw)
    questions = [q for q in benchmark["questions"] if not q.get("must_abstain")]
    engine = create_engine(str(os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")), connect_args={"connect_timeout": 10})
    selected_by_symbol = {}
    with engine.connect() as connection:
        for symbol in sorted({q["symbol"] for q in questions}):
            run_ts = connection.execute(text("SELECT max(run_ts) FROM screen_results WHERE symbol=:symbol"), {"symbol": symbol}).scalar()
            evidence = _fetch_evidence(symbol, run_ts) if run_ts else []
            selected_by_symbol[symbol] = {"run_ts": str(run_ts) if run_ts else None, "doc_ids": [int(item["id"]) for item in evidence if item.get("id") is not None]}
    details = []
    for question in questions:
        selected = set(selected_by_symbol[question["symbol"]]["doc_ids"])
        gold = set(question["gold_doc_ids"])
        details.append({"question_id": question["id"], "symbol": question["symbol"], "all_gold_included": gold.issubset(selected), "any_gold_included": bool(gold & selected), "gold_document_count": len(gold), "selected_document_count": len(selected)})
    created_at = datetime.now(timezone.utc).isoformat()
    public = {
        "artifact": "hf_v15_production_evidence_coverage", "created_at": created_at,
        "benchmark_sha256": sha256_bytes(raw), "answerable_questions": len(details),
        "all_gold_coverage": sum(d["all_gold_included"] for d in details) / len(details),
        "any_gold_coverage": sum(d["any_gold_included"] for d in details) / len(details),
        "selected_by_symbol": selected_by_symbol, "details_without_question_or_answer": details,
        "interpretation": "CURRENT_REPORT_EVIDENCE_COVERAGE_ONLY_NOT_QUERY_RETRIEVAL; HISTORICAL_QUESTION_COMPARISON_IS_DIAGNOSTIC",
        "authority": {"research_evaluation": True, "operational_admission": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), "all_gold_coverage": public["all_gold_coverage"], "any_gold_coverage": public["any_gold_coverage"]}, sort_keys=True))


if __name__ == "__main__":
    main()
