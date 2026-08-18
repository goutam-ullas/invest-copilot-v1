#!/usr/bin/env python3
"""Run BM25, pinned MiniLM, and fusion on the frozen V15 benchmark."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import bm25_rank, sha256_bytes  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-retrieval-result-2026-08-18.json"
MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def embed(texts: list[str], batch_size: int = 24) -> np.ndarray:
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
    model = AutoModel.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
    model.eval()
    out = []
    with torch.inference_mode():
        for start in range(0, len(texts), batch_size):
            batch = tokenizer(texts[start:start + batch_size], padding=True, truncation=True, max_length=256, return_tensors="pt")
            hidden = model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            out.append(torch.nn.functional.normalize(pooled, p=2, dim=1).cpu().numpy())
    return np.concatenate(out)


def fuse(left: list[int], right: list[int], k: int = 60) -> list[int]:
    scores = {}
    for ranking in (left, right):
        for position, index in enumerate(ranking, 1):
            scores[index] = scores.get(index, 0.0) + 1.0 / (k + position)
    return [i for i, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def document_ranking(passage_ranking: list[int], passage_doc_ids: list[int]) -> list[int]:
    seen = set()
    out = []
    for index in passage_ranking:
        doc_id = passage_doc_ids[index]
        if doc_id not in seen:
            seen.add(doc_id)
            out.append(doc_id)
    return out


def support_metrics(rankings: list[list[int]], gold_sets: list[set[int]], ks=(1, 5, 10, 20)) -> dict:
    if not rankings or len(rankings) != len(gold_sets):
        raise ValueError("invalid evaluation")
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


def main() -> None:
    path = PRIVATE / "hard-benchmark-v1.json"
    raw = path.read_bytes()
    benchmark = json.loads(raw)
    passages = benchmark["passages"]
    questions = benchmark["questions"]
    answerable = [q for q in questions if not q.get("must_abstain")]
    views = [f"{p['symbol']} {p['published_at'][:10]} {p['doc_type']} {p['section']} {p['text']}" for p in passages]
    passage_doc_ids = [int(p["doc_id"]) for p in passages]
    bm25 = [bm25_rank(q["question"], views) for q in questions]
    q_vec = embed([q["question"] for q in questions])
    p_vec = embed(views)
    mini = [list(np.argsort(-(q_vec[i] @ p_vec.T), kind="stable")) for i in range(len(questions))]
    fused = [fuse(bm25[i], mini[i]) for i in range(len(questions))]
    arms = {"bm25": bm25, "minilm": mini, "fusion": fused}
    answerable_indices = [i for i, q in enumerate(questions) if not q.get("must_abstain")]
    metrics = {}
    for name, rankings in arms.items():
        docs = [document_ranking(rankings[i], passage_doc_ids) for i in answerable_indices]
        metrics[name] = support_metrics(docs, [set(q["gold_doc_ids"]) for q in answerable])
    per_question = []
    for i, question in enumerate(questions):
        item = {"question_id": question["id"], "must_abstain": bool(question.get("must_abstain"))}
        for name, rankings in arms.items():
            item[f"{name}_top20_passage_indices"] = [int(index) for index in rankings[i][:20]]
            item[f"{name}_top20_doc_ids"] = document_ranking(rankings[i], passage_doc_ids)[:20]
        per_question.append(item)
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v15_retrieval_private", "created_at": created_at, "benchmark_sha256": sha256_bytes(raw), "per_question": per_question}
    private_raw = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "retrieval-v1-private.json").write_bytes(private_raw)
    public = {
        "artifact": "hf_v15_retrieval_result", "created_at": created_at,
        "benchmark_sha256": sha256_bytes(raw), "model": {"repo": MODEL_ID, "revision": MODEL_REVISION},
        "answerable_questions": len(answerable), "passage_count": len(passages), "arms": metrics,
        "private_detail_sha256": sha256_bytes(private_raw),
        "authority": {"research_evaluation": True, "operational_admission": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), "metrics": metrics}, sort_keys=True))


if __name__ == "__main__":
    main()
