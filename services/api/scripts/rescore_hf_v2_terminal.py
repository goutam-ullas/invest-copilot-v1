#!/usr/bin/env python3
"""Publish claim-narrowed V2 receipts from preserved paid-run outputs."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v2"
DOCS = ROOT / "docs" / "fund"


def write(payload: dict, name: str) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (DOCS / name).write_bytes(data)
    return sha256_bytes(data)


def main() -> None:
    now = datetime.now(timezone.utc).isoformat()
    benchmark_v1 = json.loads((DOCS / "hf-v2-owned-benchmark-receipt-2026-08-18.json").read_text())
    benchmark_v1.update({
        "artifact": "hf_v2_owned_benchmark_v2_receipt", "corrected_at": now,
        "predecessor_disposition": "V1_GOLD_SPAN_COUNT_LABEL_CORRECTED_AND_SCOPE_NARROWED",
        "gold_span_checks": benchmark_v1["answerable_count"],
        "benchmark_scope": "DIRECT_SINGLE_DOCUMENT_EXTRACTION_AND_SIMPLE_ABSTENTION_SMOKE_TEST",
        "limitations": ["NO_CALCULATIONS", "NO_MULTI_DOCUMENT_REASONING", "NO_TEMPORAL_VERSION_COMPARISON", "GLOBAL_RECENCY_DISTRACTORS_NOT_HARD_NEGATIVES", "COMPANY_IDENTITY_CAN_SHORTCUT_RELEVANCE"],
        "operational_admission_eligible": False,
    })
    benchmark_hash = write(benchmark_v1, "hf-v2-owned-benchmark-v2-receipt-2026-08-18.json")

    retrieval_v1 = json.loads((DOCS / "hf-v2-retrieval-result-2026-08-18.json").read_text())
    retrieval_v1.update({
        "artifact": "hf_v2_retrieval_v2_result", "corrected_at": now,
        "predecessor_disposition": "V1_METRICS_RETAINED_AS_EXPLORATORY_DIRECT_EXTRACTION_ONLY",
        "benchmark_receipt_v2_sha256": benchmark_hash,
        "interpretation": "EXPLORATORY_DIRECT_EXTRACTION_RETRIEVAL_SMOKE_TEST_NOT_OPERATIONAL_ADMISSION_EVIDENCE",
        "limitations": benchmark_v1["limitations"] + ["SINGLE_DESIGNATED_GOLD_DOCUMENT_PER_QUESTION_CAN_PENALIZE_ALTERNATE_SUPPORT"],
    })
    retrieval_hash = write(retrieval_v1, "hf-v2-retrieval-v2-result-2026-08-18.json")

    haiku_private_raw = (PRIVATE / "haiku-rerank-v1-private.json").read_bytes()
    haiku_private = json.loads(haiku_private_raw)
    details = haiku_private["details"]
    abstention = [d for d in details if d["question_id"] in {"Q16", "Q17", "Q18"}]
    answerable = [d for d in details if d["question_id"] not in {"Q16", "Q17", "Q18"}]
    haiku_v1 = json.loads((DOCS / "hf-v2-haiku-rerank-result-2026-08-18.json").read_text())
    haiku_v2 = {
        "artifact": "hf_v2_haiku_rerank_v2_result", "corrected_at": now,
        "predecessor_disposition": "V1_ANSWER_AND_CITATION_ACCURACY_LABELS_WITHDRAWN_AS_SEMANTICALLY_OVERSTATED",
        "resolved_model": haiku_v1["resolved_model"], "rerank_metrics": haiku_v1["rerank_metrics"],
        "required_term_conformance_rate": sum(d["answer_correct"] for d in answerable) / len(answerable),
        "designated_document_citation_rate": sum(d["citation_correct"] for d in answerable) / len(answerable),
        "simple_abstention_conformance_rate": sum(d["answer_correct"] for d in abstention) / len(abstention),
        "production_evidence_inclusion_rate": haiku_v1["production_evidence_inclusion_rate"],
        "latency_seconds": haiku_v1["latency_seconds"], "approx_input_tokens": haiku_v1["approx_input_tokens"], "approx_output_tokens": haiku_v1["approx_output_tokens"],
        "private_detail_sha256": sha256_bytes(haiku_private_raw), "retrieval_v2_sha256": retrieval_hash,
        "interpretation": "PROMISING_RERANKER_SMOKE_TEST_REQUIRES_HARD_BALANCED_BENCHMARK_BEFORE_OPERATIONAL_ADMISSION",
        "scoring_boundary": "SUBSTRING_REQUIREMENTS_AND_DESIGNATED_DOC_ID_DO_NOT_PROVE_FULL_SEMANTIC_CORRECTNESS_OR_COMPLETE_SUPPORT",
        "authority": haiku_v1["authority"],
    }
    haiku_hash = write(haiku_v2, "hf-v2-haiku-rerank-v2-result-2026-08-18.json")

    lead_private_raw = (PRIVATE / "lead-analyst" / "lead-analyst-v2-private.json").read_bytes()
    lead_private = json.loads(lead_private_raw)
    audits = lead_private["audits"]
    results = lead_private["results"]
    usages = [item["result"].get("_llm_usage") or {} for item in results]
    narrative_fallbacks = sum((item["result"].get("_narrative_source") or "") == "agent_draft_fallback" for item in results)
    quality_passes = sum(
        audit["ok"] and audit["required_field_completion_rate"] == 1.0 and audit["citation_count"] > 0
        and audit["target_ordered"] is True and audit["thesis_price_matches_input"] is True
        for audit in audits
    )
    lead_v3 = {
        "artifact": "hf_v2_lead_analyst_v3_terminal_result", "corrected_at": now,
        "predecessor_disposition": "V1_INVALID_STALE_PRICE_HARNESS; V2_EXECUTION_SUCCESS_LABEL_WITHDRAWN_AS_QUALITY_PASS",
        "resolved_model": {key: lead_private["resolved_model"].get(key) for key in ("provider", "model", "tier", "source")},
        "symbols": [item["symbol"] for item in results], "completed_workflow_runs": len(results), "operational_quality_passes": quality_passes,
        "audits": audits, "zero_citation_runs": sum(audit["citation_count"] == 0 for audit in audits),
        "incomplete_structured_output_runs": sum(audit["required_field_completion_rate"] < 1.0 for audit in audits),
        "price_mismatch_runs": sum(audit["thesis_price_matches_input"] is False for audit in audits),
        "narrative_validation_fallback_runs": narrative_fallbacks,
        "main_agent_input_tokens": sum(int(u.get("input_tokens") or 0) for u in usages),
        "main_agent_output_tokens": sum(int(u.get("output_tokens") or 0) for u in usages),
        "main_agent_estimated_cost_usd": sum(float(u.get("estimated_total_cost_usd") or 0) for u in usages),
        "total_latency_seconds": sum(float(audit["latency_seconds"]) for audit in audits),
        "private_detail_sha256": sha256_bytes(lead_private_raw),
        "interpretation": "TWO_SYMBOL_FULL_WORKFLOW_SMOKE_TEST_FAILED_OPERATIONAL_QUALITY; NOT_SHARED_BENCHMARK_OR_INVESTMENT_SKILL_EVIDENCE",
        "authority": {"supervised_diagnostic_use": True, "operational_admission": False, "autonomous_conclusions": False, "investment_alpha": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    lead_hash = write(lead_v3, "hf-v2-lead-analyst-v3-terminal-result-2026-08-18.json")
    print(json.dumps({"benchmark": benchmark_hash, "retrieval": retrieval_hash, "haiku": haiku_hash, "lead_analyst": lead_hash}, sort_keys=True))


if __name__ == "__main__":
    main()
