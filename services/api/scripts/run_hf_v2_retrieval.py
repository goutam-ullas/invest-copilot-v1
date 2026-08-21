#!/usr/bin/env python3
"""Run BM25, MiniLM, and fused retrieval on the frozen owned benchmark."""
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

from app.fund_policy.hf_research import bm25_rank, retrieval_metrics, sha256_bytes, truncate_words  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v2"
MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"


def embed(texts: list[str], batch_size: int = 16) -> np.ndarray:
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
    model = AutoModel.from_pretrained(MODEL_ID, revision=MODEL_REVISION)
    model.eval()
    chunks = []
    with torch.inference_mode():
        for start in range(0, len(texts), batch_size):
            batch = tokenizer(texts[start:start + batch_size], padding=True, truncation=True, max_length=512, return_tensors="pt")
            hidden = model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            chunks.append(torch.nn.functional.normalize(pooled, p=2, dim=1).cpu().numpy())
    return np.concatenate(chunks)


def fuse(left: list[int], right: list[int], k: int = 60) -> list[int]:
    scores = {}
    for ranking in (left, right):
        for position, index in enumerate(ranking, 1):
            scores[index] = scores.get(index, 0.0) + 1.0 / (k + position)
    return [index for index, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def main() -> None:
    benchmark_path = PRIVATE / "owned-filing-benchmark-v1.json"
    raw = benchmark_path.read_bytes()
    benchmark = json.loads(raw)
    documents = benchmark["documents"]
    all_questions = benchmark["questions"]
    answerable_indices = [i for i, q in enumerate(all_questions) if not q.get("must_abstain")]
    answerable = [all_questions[i] for i in answerable_indices]
    views = [truncate_words(f"{d['symbol']} {d['doc_type']} {d['section']} {d.get('title') or ''} {d['content']}", 350) for d in documents]
    doc_ids = [int(d["id"]) for d in documents]
    id_to_index = {doc_id: index for index, doc_id in enumerate(doc_ids)}
    questions = [q["question"] for q in all_questions]
    bm25 = [bm25_rank(question, views) for question in questions]
    q_vec = embed(questions)
    d_vec = embed(views)
    mini = [list(np.argsort(-(q_vec[i] @ d_vec.T), kind="stable")) for i in range(len(questions))]
    fused = [fuse(bm25[i], mini[i]) for i in range(len(questions))]
    expected = [id_to_index[int(q["doc_id"])] for q in answerable]
    rankings = {"bm25": bm25, "minilm": mini, "fusion": fused}
    metrics = {name: retrieval_metrics([items[i] for i in answerable_indices], expected, ks=(1, 5, 10, 20)) for name, items in rankings.items()}
    per_question = []
    for i, question in enumerate(all_questions):
        per_question.append({
            "question_id": question["id"], "expected_doc_id": question.get("doc_id"), "must_abstain": bool(question.get("must_abstain")),
            **{f"{name}_top20": [doc_ids[index] for index in items[i][:20]] for name, items in rankings.items()},
        })
    private = {
        "artifact": "hf_v2_retrieval_private", "created_at": datetime.now(timezone.utc).isoformat(),
        "benchmark_sha256": sha256_bytes(raw), "model": {"repo": MODEL_ID, "revision": MODEL_REVISION},
        "per_question": per_question,
    }
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "retrieval-v1-private.json").write_bytes(private_bytes)
    public = {
        "artifact": "hf_v2_retrieval_result", "created_at": private["created_at"],
        "benchmark_sha256": private["benchmark_sha256"], "answerable_questions": len(answerable),
        "document_count": len(documents), "common_document_view": "FIRST_350_WHITESPACE_TOKENS_WITH_METADATA",
        "arms": metrics, "model": private["model"], "private_detail_sha256": sha256_bytes(private_bytes),
        "authority": {"research_assistance_evaluation": True, "operational_admission": False, "investment_alpha": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-v2-retrieval-result-2026-08-18.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "metrics": metrics}, sort_keys=True))


if __name__ == "__main__":
    main()
