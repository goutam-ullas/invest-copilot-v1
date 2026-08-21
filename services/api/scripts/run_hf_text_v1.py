#!/usr/bin/env python3
"""Compare bounded filing-domain and general retrieval representations for V13."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pyarrow.parquet as pq
import torch
from dotenv import dotenv_values
from huggingface_hub import hf_hub_download
from sqlalchemy import create_engine, text
from transformers import AutoModel, AutoTokenizer

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import bm25_rank, retrieval_metrics, sha256_bytes, truncate_words  # noqa: E402


FINANCEBENCH_REV = "e04404e3a97f69f79c14d42f24981a1c9c3bcd18"
MINILM_REV = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
SECBERT_REV = "d511591f5e74052afdab08f1f14c4ff2a1e55749"
FILEDFACT_REV = "8f7cb7e70be8b4dc6702c24927b355c1a287e4c0"
PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1"


def _embed(model_id: str, revision: str, texts: list[str], *, batch_size: int = 12) -> np.ndarray:
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision)
    model = AutoModel.from_pretrained(model_id, revision=revision)
    model.eval()
    outputs = []
    with torch.inference_mode():
        for start in range(0, len(texts), batch_size):
            batch = tokenizer(texts[start:start + batch_size], padding=True, truncation=True, max_length=512, return_tensors="pt")
            hidden = model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
            outputs.append(pooled.cpu().numpy())
    return np.concatenate(outputs)


def _embedding_metrics(q: np.ndarray, d: np.ndarray, expected: list[int]) -> dict:
    sims = q @ d.T
    rankings = [list(np.argsort(-row, kind="stable")) for row in sims]
    return retrieval_metrics(rankings, expected)


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    fb_url = f"https://huggingface.co/datasets/PatronusAI/financebench/resolve/{FINANCEBENCH_REV}/financebench_merged.jsonl"
    response = httpx.get(fb_url, follow_redirects=True, timeout=120)
    response.raise_for_status()
    rows = [json.loads(line) for line in response.content.splitlines() if line.strip()]
    docs, doc_index, expected = [], {}, []
    for row in rows:
        evidence = "\n".join(str(x.get("evidence_text") or "") for x in row.get("evidence", []))
        key = sha256_bytes(evidence.encode())
        if key not in doc_index:
            doc_index[key] = len(docs)
            docs.append(evidence)
        expected.append(doc_index[key])
    questions = [str(row["question"]) for row in rows]
    comparison_docs = [truncate_words(doc, 350) for doc in docs]
    bm25 = retrieval_metrics([bm25_rank(q, comparison_docs) for q in questions], expected)

    model_results = {}
    embeddings = {}
    for label, model_id, revision in [
        ("general_minilm", "sentence-transformers/all-MiniLM-L6-v2", MINILM_REV),
        ("sec_bert_base_mean_pooling_diagnostic", "nlpaueb/sec-bert-base", SECBERT_REV),
    ]:
        q = _embed(model_id, revision, questions)
        d = _embed(model_id, revision, comparison_docs)
        model_results[label] = _embedding_metrics(q, d, expected)
        embeddings[label] = (model_id, revision)

    filed_path = hf_hub_download("StockAlloy/filedfact-passages", "validation.parquet", repo_type="dataset", revision=FILEDFACT_REV, local_dir=PRIVATE / "filedfact")
    filed = pq.read_table(filed_path).slice(0, 100).to_pylist()
    span_total = span_exact = 0
    for row in filed:
        text_value = str(row.get("text") or "")
        for fact in row.get("facts") or []:
            start, end = fact.get("text_start"), fact.get("text_end")
            displayed = fact.get("displayed_text")
            if isinstance(start, int) and isinstance(end, int) and isinstance(displayed, str):
                span_total += 1
                span_exact += int(text_value[start:end] == displayed)

    env = dotenv_values(API_ROOT.parent / ".env")
    db_url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    filing_changes = []
    if db_url:
        engine = create_engine(str(db_url), connect_args={"connect_timeout": 10})
        query = text("""
            WITH ranked AS (
              SELECT symbol, published_at, content,
                     row_number() OVER (PARTITION BY symbol ORDER BY published_at DESC) AS rn
              FROM company_docs
              WHERE section IN ('ITEM_1A_RISK_FACTORS','ITEM_2_MDA_10Q')
                AND content IS NOT NULL AND length(content) >= 500
            )
            SELECT symbol, published_at, content FROM ranked WHERE rn <= 2
            ORDER BY symbol, published_at DESC LIMIT 40
        """)
        with engine.connect() as connection:
            owned = [dict(row) for row in connection.execute(query).mappings()]
        pairs = []
        by_symbol = {}
        for row in owned:
            by_symbol.setdefault(row["symbol"], []).append(row)
        for symbol, items in by_symbol.items():
            if len(items) == 2:
                pairs.append((symbol, str(items[0]["content"]), str(items[1]["content"]), str(items[0]["published_at"]), str(items[1]["published_at"])))
        if pairs:
            flat = [text_value for _, current, prior, _, _ in pairs for text_value in (current, prior)]
            for label, (model_id, revision) in embeddings.items():
                vec = _embed(model_id, revision, flat)
                for idx, (symbol, _, _, current_at, prior_at) in enumerate(pairs):
                    score = float(vec[2 * idx] @ vec[2 * idx + 1])
                    entry = next((x for x in filing_changes if x["symbol"] == symbol), None)
                    if entry is None:
                        entry = {"symbol": symbol, "current_at": current_at, "prior_at": prior_at}
                        filing_changes.append(entry)
                    entry[f"{label}_cosine"] = score

    public = {
        "artifact": "hf_text_v2_result", "generated_at": datetime.now(timezone.utc).isoformat(),
        "predecessor_disposition": "V1_RETRIEVAL_COMPARISON_WITHDRAWN_BECAUSE_CORPUS_LENGTHS_DIFFERED",
        "financebench": {"revision": FINANCEBENCH_REV, "license_disposition": "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE", "rows": len(rows), "documents": len(docs), "common_document_view": "FIRST_350_WHITESPACE_TOKENS", "bm25": bm25, "embedding_results": model_results},
        "filedfact": {"revision": FILEDFACT_REV, "license": "cc-by-nc-4.0", "license_disposition": "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE", "rows_sampled": len(filed), "span_checks": span_total, "exact_span_rate": span_exact / span_total if span_total else None},
        "owned_filing_change_diagnostics": filing_changes,
        "holds": {"ProsusAI/finbert": "LICENSE_NOT_DECLARED_NO_EXECUTION", "economic_feature": "NOT_AUTHORIZED_OR_TESTED"},
        "limitations": ["GOLD_EVIDENCE_CORPUS_ONLY_NOT_REALISTIC_NEGATIVES", "MEAN_POOLING_DOES_NOT_ESTABLISH_SENTENCE_RETRIEVER_QUALITY", "NO_OPERATIONAL_OR_ECONOMIC_ADMISSION"],
        "authority": {"research_assistance_diagnostic": True, "risk_surveillance_candidate": False, "alpha_evidence": False, "strategy_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-text-v2-result-2026-08-17.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "retrieval": model_results, "filedfact_exact_span_rate": public["filedfact"]["exact_span_rate"]}, sort_keys=True))


if __name__ == "__main__":
    main()
