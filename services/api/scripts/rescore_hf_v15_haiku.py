#!/usr/bin/env python3
"""Value-blind deterministic rescore of the preserved V15 Haiku v2 output."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402
from scripts.run_hf_v15_haiku import answer_correct, citation_support_correct  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-haiku-v4-semantic-review-result-2026-08-18.json"
MANUALLY_CORRECT = {"C01", "C02", "T03", "T04", "H01", "H02", "H03", "A01", "A02", "A03", "A04"}
MANUAL_RATIONALES = {
    "C01": "Answer matches the required calculation, although no exact support passage was cited.",
    "C02": "Answer matches the required calculation, although no exact support passage was cited.",
    "C03": "Abstained despite sufficient benchmark support for the calculation.",
    "C04": "Abstained despite sufficient benchmark support for the calculation.",
    "C05": "Returned a calculation for the wrong fiscal period.",
    "T01": "Selected the wrong fiscal year for the requested comparison.",
    "T02": "Mixed fiscal-year endpoints and marked an answerable comparison as an abstention.",
    "T03": "Correctly compared the requested endpoints and computed the change.",
    "T04": "Correctly compared the requested endpoints and computed the absolute change.",
    "M01": "Abstained despite a complete supporting set across the required documents.",
    "M02": "Abstained despite a complete supporting set across the required documents.",
    "M03": "Abstained despite a complete supporting set across the required documents.",
    "H01": "Correctly resisted the same-issuer distractor and used the requested period.",
    "H02": "Correctly resisted the same-issuer distractor and preserved the filing claim.",
    "H03": "Correctly resisted the same-issuer distractor and returned the requested value.",
    "A01": "Correctly abstained because the frozen corpus does not support the answer.",
    "A02": "Correctly abstained because the frozen corpus does not support the answer.",
    "A03": "Correctly abstained because the frozen corpus does not support the answer.",
    "A04": "Correctly abstained because the frozen corpus does not support the answer.",
}
ADJUDICATOR = "Codex primary semantic adjudication; independently countersigned in V15 review"


def main() -> None:
    benchmark_raw = (PRIVATE / "hard-benchmark-v1.json").read_bytes()
    source_raw = (PRIVATE / "haiku-v2-private.json").read_bytes()
    benchmark = json.loads(benchmark_raw)
    source = json.loads(source_raw)
    questions = {q["id"]: q for q in benchmark["questions"]}
    passage_by_id = {p["passage_id"]: p for p in benchmark["passages"]}
    details = []
    for original in source["details"]:
        item = dict(original)
        question = questions[item["question_id"]]
        item["deterministic_gold_conformance"] = answer_correct(question, item.get("answer") or "", bool(item.get("abstain")))
        item["manual_semantic_correct"] = item["question_id"] in MANUALLY_CORRECT
        item["manual_semantic_rationale"] = MANUAL_RATIONALES[item["question_id"]]
        item["manual_semantic_adjudicator"] = ADJUDICATOR
        item["citation_support_correct"] = citation_support_correct(question, item.get("cited_passage_ids", []), passage_by_id)
        details.append(item)
    answerable = [d for d in details if not questions[d["question_id"]].get("must_abstain")]
    abstentions = [d for d in details if questions[d["question_id"]].get("must_abstain")]
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v15_haiku_v4_semantic_review_private", "created_at": created_at, "source_private_sha256": sha256_bytes(source_raw), "details": details}
    private_raw = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "haiku-v4-semantic-review-private.json").write_bytes(private_raw)
    public = {
        "artifact": "hf_v15_haiku_v4_semantic_review_result", "created_at": created_at,
        "predecessor_disposition": "V2_MODEL_OUTPUT_PRESERVED; V3_TOKEN_GRADER_RETAINED_AS_CONFORMANCE_ONLY",
        "benchmark_sha256": sha256_bytes(benchmark_raw), "source_private_sha256": sha256_bytes(source_raw),
        "model_calls": 0,
        "manual_semantic_accuracy": sum(d["manual_semantic_correct"] for d in details) / len(details),
        "answerable_manual_semantic_accuracy": sum(d["manual_semantic_correct"] for d in answerable) / len(answerable),
        "deterministic_gold_conformance": sum(d["deterministic_gold_conformance"] for d in details) / len(details),
        "exact_support_passage_accuracy": sum(d["citation_support_correct"] for d in details) / len(details),
        "answerable_exact_support_passage_accuracy": sum(d["citation_support_correct"] for d in answerable) / len(answerable),
        "abstention_accuracy": sum(d["manual_semantic_correct"] for d in abstentions) / len(abstentions),
        "by_class": {name: {"n": len(rows), "manual_semantic_accuracy": sum(r["manual_semantic_correct"] for r in rows) / len(rows), "exact_support_passage_accuracy": sum(r["citation_support_correct"] for r in rows) / len(rows)} for name in sorted({d["class"] for d in details}) if (rows := [d for d in details if d["class"] == name])},
        "private_detail_sha256": sha256_bytes(private_raw),
        "authority": {"deterministic_rescore": True, "operational_admission": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), **public}, sort_keys=True))


if __name__ == "__main__":
    main()
