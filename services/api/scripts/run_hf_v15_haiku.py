#!/usr/bin/env python3
"""Rerank and answer the frozen V15 benchmark with conservative Haiku."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
for key, value in dotenv_values(API_ROOT.parent / ".env").items():
    if value is not None:
        os.environ.setdefault(key, value)
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402
from app.integrations.openai_llm import complete_json  # noqa: E402
from app.llm.registry import resolve_llm  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-haiku-v2-result-2026-08-18.json"


def support_metrics(rankings: list[list[int]], gold_sets: list[set[int]], ks=(1, 5, 10, 20)) -> dict:
    result = {"n": len(rankings)}
    reciprocal = []
    for k in ks:
        result[f"any_support_recall_at_{k}"] = sum(bool(set(r[:k]) & g) for r, g in zip(rankings, gold_sets)) / len(rankings)
        result[f"all_support_recall_at_{k}"] = sum(g.issubset(set(r[:k])) for r, g in zip(rankings, gold_sets)) / len(rankings)
    for ranking, gold in zip(rankings, gold_sets):
        complete_rank = max((ranking.index(doc) + 1 for doc in gold if doc in ranking), default=0)
        reciprocal.append(1.0 / complete_rank if complete_rank and gold.issubset(set(ranking[:complete_rank])) else 0.0)
    result["complete_support_mrr"] = sum(reciprocal) / len(reciprocal)
    return result


def normalized(value: object) -> str:
    return " ".join(re.findall(r"[a-z0-9.+-]+", str(value or "").lower()))


def strict_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise ValueError(f"invalid boolean: {value!r}")


def observed_numbers(value: object) -> list[float]:
    text_value = str(value or "").lower().replace(",", "")
    found = [-float(match.group(1)) for match in re.finditer(r"\((\d+(?:\.\d+)?)\)\s*(?:%|percent)", text_value)]
    for match in re.finditer(r"(?P<context>decreased|declined|down|lower)?\s*(?P<number>[-+]?\d+(?:\.\d+)?)\s*(?P<unit>%|percent|percentage points|million|billion)?", text_value):
        number = float(match.group("number"))
        if match.group("context") and number > 0:
            number *= -1
        found.append(number)
    return found


def answer_correct(question: dict, answer: str, abstain: bool) -> bool:
    if question.get("must_abstain"):
        return abstain and not str(answer or "").strip()
    if abstain:
        return False
    value = normalized(answer)
    if any(normalized(term) not in value for term in question.get("required_terms", [])):
        return False
    observed = observed_numbers(answer)
    for expected in question.get("expected_numbers", []):
        expected = float(expected)
        tolerance = 0.02 if abs(expected) < 1000 else 0.005
        if not any(math.isclose(candidate, expected, rel_tol=tolerance, abs_tol=0.06) for candidate in observed):
            return False
    return bool(question.get("expected_numbers") or question.get("required_terms"))


def citation_support_correct(question: dict, cited_passage_ids: list[str], passage_by_id: dict[str, dict]) -> bool:
    if question.get("must_abstain"):
        return not cited_passage_ids
    cited = [passage_by_id[value] for value in cited_passage_ids if value in passage_by_id]
    for raw_doc_id, terms in question.get("support_terms", {}).items():
        combined = normalized(" ".join(p["text"] for p in cited if int(p["doc_id"]) == int(raw_doc_id)))
        if not combined or any(normalized(term) not in combined for term in terms):
            return False
    return True


def main() -> None:
    benchmark_raw = (PRIVATE / "hard-benchmark-v1.json").read_bytes()
    retrieval_raw = (PRIVATE / "retrieval-v1-private.json").read_bytes()
    benchmark = json.loads(benchmark_raw)
    retrieval = json.loads(retrieval_raw)
    questions = {q["id"]: q for q in benchmark["questions"]}
    passages = benchmark["passages"]
    passage_by_id = {p["passage_id"]: p for p in passages}
    resolved = resolve_llm("haiku_triage")
    schema = {"top_passage_ids": ["doc:chunk"], "answer": "string", "cited_passage_ids": ["doc:chunk"], "abstain": False}
    details = []
    input_chars = output_chars = 0
    started = time.monotonic()
    for item in retrieval["per_question"]:
        question = questions[item["question_id"]]
        # V15-B is staged: the deterministic retrieval result selects the best
        # primary arm before any paid reranker output is opened. BM25 won that
        # gate on complete-support recall and therefore supplies this run.
        indices = item["bm25_top20_passage_indices"]
        candidates = [passages[index] for index in indices]
        candidate_ids = {p["passage_id"] for p in candidates}
        rendered = []
        for p in candidates:
            rendered.append(f"PASSAGE {p['passage_id']} | {p['symbol']} | {p['published_at'][:10]} | {p['doc_type']} | {p['section']}\n{p['text']}")
        user = (
            f"QUESTION: {question['question']}\n\nCANDIDATES:\n" + "\n\n".join(rendered)
            + "\n\nRank up to eight passages. Calculate when required. Use only the candidates. "
              "Cite every passage needed for the answer. If the exact answer is unavailable, "
              "set abstain=true, use an empty answer, and cite nothing."
        )
        input_chars += len(user)
        t0 = time.monotonic()
        response = complete_json(
            "haiku_triage",
            "You are a conservative filing-evidence reranker and calculator. Return strict JSON and never use outside knowledge.",
            user, schema, model="claude-haiku-4-5",
        )
        elapsed = time.monotonic() - t0
        output_chars += len(json.dumps(response))
        top = [str(x) for x in response.get("top_passage_ids", []) if str(x) in candidate_ids][:8]
        citations = [str(x) for x in response.get("cited_passage_ids", []) if str(x) in candidate_ids]
        abstain = strict_bool(response.get("abstain"))
        details.append({
            "question_id": question["id"], "class": question["class"], "top_passage_ids": top,
            "answer": response.get("answer") or "", "cited_passage_ids": citations,
            "abstain": abstain, "answer_correct": answer_correct(question, response.get("answer") or "", abstain),
            "citation_support_correct": citation_support_correct(question, citations, passage_by_id),
            "latency_seconds": elapsed,
        })
    answerable = [d for d in details if not questions[d["question_id"]].get("must_abstain")]
    abstentions = [d for d in details if questions[d["question_id"]].get("must_abstain")]
    reranked_docs = []
    gold_sets = []
    for detail in answerable:
        question = questions[detail["question_id"]]
        top_doc_ids = []
        for pid in detail["top_passage_ids"]:
            doc_id = int(pid.split(":", 1)[0])
            if doc_id not in top_doc_ids:
                top_doc_ids.append(doc_id)
        original = next(x for x in retrieval["per_question"] if x["question_id"] == detail["question_id"])["bm25_top20_doc_ids"]
        reranked_docs.append(top_doc_ids + [doc for doc in original if doc not in top_doc_ids])
        gold_sets.append(set(question["gold_doc_ids"]))
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v15_haiku_v2_private", "created_at": created_at, "benchmark_sha256": sha256_bytes(benchmark_raw), "retrieval_sha256": sha256_bytes(retrieval_raw), "resolved_model": resolved.to_dict(), "details": details}
    private_raw = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "haiku-v2-private.json").write_bytes(private_raw)
    public = {
        "artifact": "hf_v15_haiku_v2_result", "created_at": created_at,
        "predecessor_disposition": "V1_ABSTENTION_BOOLEAN_COERCION_DEFECT_PRESERVED",
        "benchmark_sha256": sha256_bytes(benchmark_raw), "resolved_model": {"provider": resolved.provider, "model": resolved.model, "tier": resolved.tier, "source": resolved.source},
        "candidate_arm": "bm25_selected_by_pre_reranker_primary_gate",
        "rerank_metrics": support_metrics(reranked_docs, gold_sets),
        "deterministic_gold_conformance": sum(d["answer_correct"] for d in details) / len(details),
        "answerable_gold_conformance": sum(d["answer_correct"] for d in answerable) / len(answerable),
        "exact_support_passage_accuracy": sum(d["citation_support_correct"] for d in details) / len(details),
        "abstention_accuracy": sum(d["answer_correct"] for d in abstentions) / len(abstentions),
        "by_class": {name: {"n": len(rows), "gold_conformance": sum(r["answer_correct"] for r in rows) / len(rows), "exact_support_passage_accuracy": sum(r["citation_support_correct"] for r in rows) / len(rows)} for name in sorted({d["class"] for d in details}) if (rows := [d for d in details if d["class"] == name])},
        "latency_seconds": time.monotonic() - started, "approx_input_tokens": input_chars // 4, "approx_output_tokens": output_chars // 4,
        "private_detail_sha256": sha256_bytes(private_raw),
        "authority": {"research_evaluation": True, "operational_admission": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), **public}, sort_keys=True))


if __name__ == "__main__":
    main()
