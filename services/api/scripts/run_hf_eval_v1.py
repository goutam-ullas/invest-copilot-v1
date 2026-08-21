#!/usr/bin/env python3
"""Run V13 HF-EVAL on pinned FinanceBench with BM25 and a bounded LLM sample."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
from anthropic import Anthropic
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import answer_equivalent, bm25_rank, infer_unit_hint, retrieval_metrics, sha256_bytes  # noqa: E402


REVISION = "e04404e3a97f69f79c14d42f24981a1c9c3bcd18"
URL = f"https://huggingface.co/datasets/PatronusAI/financebench/resolve/{REVISION}/financebench_merged.jsonl"
PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1"


def _download() -> tuple[bytes, list[dict]]:
    response = httpx.get(URL, timeout=120, follow_redirects=True)
    response.raise_for_status()
    raw = response.content
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    return raw, rows


def _documents(rows: list[dict]) -> tuple[list[str], list[int]]:
    docs: list[str] = []
    index: dict[str, int] = {}
    expected: list[int] = []
    for row in rows:
        text = "\n".join(str(item.get("evidence_text") or "") for item in row.get("evidence", []))
        key = sha256_bytes(text.encode("utf-8"))
        if key not in index:
            index[key] = len(docs)
            docs.append(text)
        expected.append(index[key])
    return docs, expected


def _parse_answer(text: str) -> tuple[str, bool]:
    answer = re.search(r"^\s*(?:\*\*)?ANSWER(?:\*\*)?:\s*(.+)$", text, re.I | re.M)
    citation = bool(re.search(r"^\s*(?:\*\*)?EVIDENCE(?:\*\*)?:\s*E1(?:\s|$)", text, re.I | re.M))
    return (answer.group(1).strip() if answer else text.strip()), citation


def _llm_eval(rows: list[dict], model: str, api_key: str) -> tuple[dict, list[dict]]:
    client = Anthropic(api_key=api_key)
    # Fixed stride gives broad question-type coverage without outcome-based selection.
    chosen = [rows[i] for i in range(0, len(rows), max(1, len(rows) // 20))][:20]
    details = []
    input_tokens = output_tokens = 0
    for row in chosen:
        evidence = "\n".join(str(x.get("evidence_text") or "") for x in row.get("evidence", []))[:24000]
        prompt = (
            "Use only E1 below. Your FIRST line must be exactly ANSWER: <concise answer> or ANSWER: ABSTAIN. "
            "Do not place analysis before the answer. Your SECOND line must be EVIDENCE: E1.\n\n"
            f"QUESTION: {row['question']}\n\nE1:\n{evidence}"
        )
        response = client.messages.create(model=model, max_tokens=160, temperature=0, messages=[{"role": "user", "content": prompt}])
        text = "".join(getattr(block, "text", "") for block in response.content)
        answer, cited = _parse_answer(text)
        input_tokens += int(response.usage.input_tokens)
        output_tokens += int(response.usage.output_tokens)
        details.append({
            "id": row["financebench_id"], "question_type": row.get("question_type"),
            "correct": answer_equivalent(answer, row.get("answer"), unit_hint=infer_unit_hint(row.get("question"))), "cited": cited,
            "answer": answer, "expected": row.get("answer"),
        })

    abstentions = 0
    for row in chosen[:5]:
        prompt = (
            "Use only the supplied evidence. If it does not support the answer, output exactly ANSWER: ABSTAIN.\n\n"
            f"QUESTION: {row['question']}\n\nEVIDENCE: No relevant financial evidence is supplied."
        )
        response = client.messages.create(model=model, max_tokens=40, temperature=0, messages=[{"role": "user", "content": prompt}])
        text = "".join(getattr(block, "text", "") for block in response.content)
        input_tokens += int(response.usage.input_tokens)
        output_tokens += int(response.usage.output_tokens)
        abstentions += int("ABSTAIN" in text.upper())
    summary = {
        "model": model, "n_answered": len(details),
        "answer_accuracy": sum(x["correct"] for x in details) / len(details),
        "citation_compliance": sum(x["cited"] for x in details) / len(details),
        "unsupported_abstention_rate": abstentions / 5,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
    }
    return summary, details


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw, rows = _download()
    (PRIVATE / "financebench_merged.jsonl").write_bytes(raw)
    docs, expected = _documents(rows)
    rankings = [bm25_rank(row["question"], docs) for row in rows]
    bm25 = retrieval_metrics(rankings, expected)
    env = dotenv_values(API_ROOT.parent / ".env")
    api_key = str(env.get("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY") or "")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY unavailable")
    model = str(os.getenv("HF_EVAL_MODEL") or "claude-haiku-4-5-20251001")
    llm, details = _llm_eval(rows, model, api_key)
    private = {"details": details, "dataset_sha256": sha256_bytes(raw)}
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "hf-eval-v4-private.json").write_bytes(private_bytes)
    public = {
        "artifact": "hf_eval_v4_result", "generated_at": datetime.now(timezone.utc).isoformat(),
        "predecessor_disposition": "V1_V3_REJECTED_MEASUREMENT_HARNESS_LINE_AND_PRIMARY_ANSWER_AMBIGUITY_FINAL_RERUN",
        "source": {"repo": "PatronusAI/financebench", "revision": REVISION, "sha256": sha256_bytes(raw), "license": "cc-by-nc-4.0", "use": "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE"},
        "content_sanity": {"rows": len(rows), "documents": len(docs), "first_id": rows[0]["financebench_id"], "last_id": rows[-1]["financebench_id"], "question_types": sorted({str(r.get("question_type")) for r in rows})},
        "bm25_retrieval": bm25, "bounded_llm_evaluation": llm,
        "private_detail_sha256": sha256_bytes(private_bytes),
        "authority": {"operations_evaluation": True, "strategy_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-eval-v4-result-2026-08-17.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "bm25": bm25, "llm": llm}, sort_keys=True))


if __name__ == "__main__":
    main()
