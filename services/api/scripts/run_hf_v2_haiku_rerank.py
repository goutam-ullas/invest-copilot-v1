#!/usr/bin/env python3
"""Run Haiku reranking/reading and audit current Lead Analyst evidence inclusion."""
from __future__ import annotations

import json
import os
import re
import sys
import time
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
from app.fund_policy.hf_research import retrieval_metrics, sha256_bytes, truncate_words  # noqa: E402
from app.integrations.openai_llm import complete_json  # noqa: E402
from app.llm.registry import resolve_llm  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v2"


def normalized(value: str) -> str:
    text_value = str(value or "").lower().replace("%", " percent ")
    text_value = re.sub(r"\bover\b", "more than", text_value)
    return " ".join(re.findall(r"[a-z0-9]+", text_value))


def terms_present(answer: str, terms: list[str]) -> bool:
    value = normalized(answer)
    return bool(terms) and all(normalized(term) in value for term in terms)


def strict_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise ValueError(f"invalid boolean value: {value!r}")


def main() -> None:
    benchmark_raw = (PRIVATE / "owned-filing-benchmark-v1.json").read_bytes()
    retrieval_raw = (PRIVATE / "retrieval-v1-private.json").read_bytes()
    benchmark = json.loads(benchmark_raw)
    retrieval = json.loads(retrieval_raw)
    docs = {int(doc["id"]): doc for doc in benchmark["documents"]}
    questions = {q["id"]: q for q in benchmark["questions"]}
    resolved = resolve_llm("haiku_triage")
    details = []
    total_input_chars = total_output_chars = 0
    started = time.monotonic()
    schema = {"top_ids": [1, 2, 3, 4, 5], "answer": "string or empty", "cited_doc_ids": [1], "abstain": False}
    for item in retrieval["per_question"]:
        question = questions[item["question_id"]]
        candidate_ids = [int(value) for value in item["fusion_top20"]]
        passages = []
        for doc_id in candidate_ids:
            doc = docs[doc_id]
            passage = truncate_words(doc["content"], 220)
            passages.append(f"DOC {doc_id} | {doc['symbol']} | {doc['doc_type']} | {doc['section']}\n{passage}")
        user = (
            f"QUESTION: {question['question']}\n\nCANDIDATES:\n" + "\n\n".join(passages)
            + "\n\nRank the five documents most useful for answering. Answer only from these candidates. "
              "If the exact answer is not present, set abstain=true, return an empty answer, and cite no documents."
        )
        total_input_chars += len(user)
        t0 = time.monotonic()
        response = complete_json(
            "haiku_triage",
            "You are a conservative financial-evidence reranker. Never use outside knowledge. Return strict JSON.",
            user, schema, model="claude-haiku-4-5",
        )
        latency = time.monotonic() - t0
        total_output_chars += len(json.dumps(response))
        top_ids = [int(x) for x in response.get("top_ids", []) if str(x).isdigit() and int(x) in candidate_ids][:5]
        citations = [int(x) for x in response.get("cited_doc_ids", []) if str(x).isdigit() and int(x) in candidate_ids]
        must_abstain = bool(question.get("must_abstain"))
        abstain = strict_bool(response.get("abstain"))
        answer_correct = abstain if must_abstain else (not abstain and terms_present(str(response.get("answer") or ""), question["required_terms"]))
        citation_correct = not citations if must_abstain else int(question["doc_id"]) in citations
        details.append({
            "question_id": question["id"], "candidate_ids": candidate_ids, "top_ids": top_ids,
            "answer": response.get("answer"), "cited_doc_ids": citations, "abstain": abstain,
            "answer_correct": answer_correct, "citation_correct": citation_correct, "latency_seconds": latency,
        })

    answerable = [q for q in benchmark["questions"] if not q.get("must_abstain")]
    detail_map = {d["question_id"]: d for d in details}
    rankings = []
    expected = []
    for question in answerable:
        candidate_ids = detail_map[question["id"]]["candidate_ids"]
        top = detail_map[question["id"]]["top_ids"]
        remainder = [doc_id for doc_id in candidate_ids if doc_id not in top]
        rankings.append(top + remainder)
        expected.append(int(question["doc_id"]))
    rerank_metrics = retrieval_metrics(rankings, expected, ks=(1, 5, 10, 20))

    database_url = os.environ.get("NEON_CONN_STR") or os.environ.get("DATABASE_URL")
    engine = create_engine(str(database_url), connect_args={"connect_timeout": 10})
    production = []
    with engine.connect() as connection:
        for question in answerable:
            run_ts = connection.execute(text("SELECT max(run_ts) FROM screen_results WHERE symbol=:symbol"), {"symbol": question["symbol"]}).scalar()
            selected = _fetch_evidence(question["symbol"], run_ts) if run_ts else []
            selected_ids = [int(doc["id"]) for doc in selected if doc.get("id") is not None]
            production.append({"question_id": question["id"], "expected_doc_id": question["doc_id"], "selected_ids": selected_ids, "included": int(question["doc_id"]) in selected_ids})

    private = {
        "artifact": "hf_v2_haiku_rerank_private", "created_at": datetime.now(timezone.utc).isoformat(),
        "benchmark_sha256": sha256_bytes(benchmark_raw), "retrieval_sha256": sha256_bytes(retrieval_raw),
        "resolved_model": resolved.to_dict(), "details": details, "production_evidence_inclusion": production,
    }
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    (PRIVATE / "haiku-rerank-v1-private.json").write_bytes(private_bytes)
    public = {
        "artifact": "hf_v2_haiku_rerank_result", "created_at": private["created_at"],
        "resolved_model": {"provider": resolved.provider, "model": resolved.model, "tier": resolved.tier, "source": resolved.source},
        "rerank_metrics": rerank_metrics,
        "answer_accuracy": sum(d["answer_correct"] for d in details) / len(details),
        "citation_accuracy": sum(d["citation_correct"] for d in details) / len(details),
        "abstention_accuracy": sum(d["answer_correct"] for d in details if questions[d["question_id"]].get("must_abstain")) / 3,
        "production_evidence_inclusion_rate": sum(x["included"] for x in production) / len(production),
        "latency_seconds": time.monotonic() - started, "approx_input_tokens": total_input_chars // 4,
        "approx_output_tokens": total_output_chars // 4, "private_detail_sha256": sha256_bytes(private_bytes),
        "authority": {"research_assistance_evaluation": True, "operational_admission": False, "investment_alpha": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-v2-haiku-rerank-result-2026-08-18.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "rerank": rerank_metrics, "answer_accuracy": public["answer_accuracy"], "abstention_accuracy": public["abstention_accuracy"]}, sort_keys=True))


if __name__ == "__main__":
    main()
