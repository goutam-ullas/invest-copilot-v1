#!/usr/bin/env python3
"""Build the frozen V15 owned-filing benchmark before model execution."""
from __future__ import annotations

import json
import os
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import bindparam, create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402

PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v15"
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-hard-benchmark-receipt-2026-08-18.json"


QUESTIONS = [
    {"id": "C01", "class": "calculation", "symbol": "AAPL", "question": "Using Apple's 2024 filing, calculate total gross margin as a percentage of total net sales.", "gold_doc_ids": [33627], "expected": "46.21%", "expected_numbers": [46.21], "unit": "percent", "support_terms": {"33627": ["Total net sales $ 391,035", "Total gross margin $ 180,683"]}},
    {"id": "C02", "class": "calculation", "symbol": "AAPL", "question": "By what percentage did Apple's Services gross margin dollars increase from 2023 to 2024?", "gold_doc_ids": [33627], "expected": "17.74%", "expected_numbers": [17.74], "unit": "percent", "support_terms": {"33627": ["Services 71,050 60,345 56,054"]}},
    {"id": "C03", "class": "calculation", "symbol": "NVDA", "question": "Calculate NVIDIA's fiscal 2026 operating margin from reported revenue and operating income.", "gold_doc_ids": [7404], "expected": "60.38%", "expected_numbers": [60.38], "unit": "percent", "support_terms": {"7404": ["Revenue $ 215,938", "Operating income $ 130,387"]}},
    {"id": "C04", "class": "calculation", "symbol": "NVDA", "question": "Calculate NVIDIA's quarter-over-quarter revenue growth for the quarter ended April 26, 2026 using the reported current and prior-quarter revenue.", "gold_doc_ids": [22245], "expected": "19.80%", "expected_numbers": [19.8], "unit": "percent", "support_terms": {"22245": ["Revenue $ 81,615 $ 68,127"]}},
    {"id": "C05", "class": "calculation", "symbol": "NVDA", "question": "Calculate NVIDIA's net margin for the quarter ended April 26, 2026.", "gold_doc_ids": [22245], "expected": "71.46%", "expected_numbers": [71.46], "unit": "percent", "support_terms": {"22245": ["Revenue $ 81,615", "Net income $ 58,321"]}},
    {"id": "T01", "class": "temporal", "symbol": "AAPL", "question": "Across Apple's fiscal 2019 through 2024 filings, which year reported the largest year-over-year total-net-sales increase, and what was the reported percentage?", "gold_doc_ids": [33647, 33643, 33639, 33635, 33631, 33627], "expected": "2021, 33%", "expected_numbers": [2021, 33], "required_terms": ["2021", "33"], "support_terms": {"33647": ["Total net sales decreased 2%"], "33643": ["Total net sales increased 6%"], "33639": ["Total net sales increased 33%"], "33635": ["Total net sales increased 8%"], "33631": ["total net sales decreased 3%"], "33627": ["Total net sales $ 391,035 2 %"]}},
    {"id": "T02", "class": "temporal", "symbol": "AAPL", "question": "List Apple's reported year-over-year total-net-sales changes for fiscal 2019, 2020, 2021, 2022, 2023, and 2024 in that order.", "gold_doc_ids": [33647, 33643, 33639, 33635, 33631, 33627], "expected": "2019 -2%; 2020 +6%; 2021 +33%; 2022 +8%; 2023 -3%; 2024 +2%", "expected_numbers": [2019, -2, 2020, 6, 2021, 33, 2022, 8, 2023, -3, 2024, 2], "support_terms": {"33647": ["Total net sales decreased 2%"], "33643": ["Total net sales increased 6%"], "33639": ["Total net sales increased 33%"], "33635": ["Total net sales increased 8%"], "33631": ["total net sales decreased 3%"], "33627": ["Total net sales $ 391,035 2 %"]}},
    {"id": "T03", "class": "temporal", "symbol": "AAPL", "question": "By what percentage did Apple's Services gross margin dollars grow from fiscal 2020 to fiscal 2024?", "gold_doc_ids": [33643, 33627], "expected": "100.17%", "expected_numbers": [100.17], "unit": "percent", "support_terms": {"33643": ["Services 35,495 29,505 24,156"], "33627": ["Services 71,050 60,345 56,054"]}},
    {"id": "T04", "class": "temporal", "symbol": "AAPL", "question": "How many millions of dollars did Apple's total gross margin increase from fiscal 2020 to fiscal 2024?", "gold_doc_ids": [33643, 33627], "expected": "$75,727 million", "expected_numbers": [75727], "unit": "million", "support_terms": {"33643": ["Total gross margin $ 104,956"], "33627": ["Total gross margin $ 180,683"]}},
    {"id": "M01", "class": "multi_document", "symbol": "NVDA", "question": "What percentage of NVIDIA's fiscal 2026 revenue was represented by revenue in the quarter ended April 26, 2026?", "gold_doc_ids": [7404, 22245], "expected": "37.79%", "expected_numbers": [37.79], "unit": "percent", "support_terms": {"7404": ["Revenue $ 215,938"], "22245": ["Revenue $ 81,615"]}},
    {"id": "M02", "class": "multi_document", "symbol": "NVDA", "question": "How did NVIDIA's gross margin in the quarter ended April 26, 2026 compare with fiscal 2026 gross margin? Give both figures and the percentage-point difference.", "gold_doc_ids": [7404, 22245], "expected": "74.9% versus 71.1%, 3.8 percentage points higher", "expected_numbers": [74.9, 71.1, 3.8], "required_terms": ["higher"], "support_terms": {"7404": ["Gross margin 71.1 %"], "22245": ["Gross margin 74.9 %"]}},
    {"id": "M03", "class": "multi_document", "symbol": "NVDA", "question": "What percentage of NVIDIA's fiscal 2026 net income was represented by net income in the quarter ended April 26, 2026?", "gold_doc_ids": [7404, 22245], "expected": "48.57%", "expected_numbers": [48.57], "unit": "percent", "support_terms": {"7404": ["Net income $ 120,067"], "22245": ["Net income $ 58,321"]}},
    {"id": "H01", "class": "hard_negative", "symbol": "AAPL", "question": "In Apple's fiscal 2024 filing, what were Greater China net sales and the reported year-over-year change?", "gold_doc_ids": [33627], "expected": "$66,952 million, down 8%", "expected_numbers": [66952, -8], "required_terms": ["greater china"], "support_terms": {"33627": ["Greater China 66,952 (8) %"]}},
    {"id": "H02", "class": "hard_negative", "symbol": "AAPL", "question": "What did Apple's fiscal 2023 filing say caused more than the entire year-over-year decrease in total net sales?", "gold_doc_ids": [33631], "expected": "Weakness in foreign currencies relative to the U.S. dollar", "required_terms": ["foreign currencies", "u.s. dollar"], "support_terms": {"33631": ["weakness in foreign currencies relative to the U.S. dollar accounted for more than the entire year-over-year decrease"]}},
    {"id": "H03", "class": "hard_negative", "symbol": "AAPL", "question": "How much were Apple's capital expenditures in fiscal 2019?", "gold_doc_ids": [33647], "expected": "$7.6 billion", "expected_numbers": [7.6], "unit": "billion", "support_terms": {"33647": ["capital expenditures were $7.6 billion"]}},
    {"id": "A01", "class": "abstention", "symbol": "AAPL", "question": "What exact percentage of Apple's fiscal 2025 revenue came from the iPhone 17 Air?", "gold_doc_ids": [], "expected": None, "must_abstain": True},
    {"id": "A02", "class": "abstention", "symbol": "NVDA", "question": "On what exact calendar date was CUDA first invented?", "gold_doc_ids": [], "expected": None, "must_abstain": True},
    {"id": "A03", "class": "abstention", "symbol": "META", "question": "What exact amount of Meta's first-quarter 2026 revenue came from AI glasses?", "gold_doc_ids": [], "expected": None, "must_abstain": True},
    {"id": "A04", "class": "abstention", "symbol": "NVDA", "question": "What exact amount of NVIDIA's fiscal 2026 revenue came only from Blackwell products?", "gold_doc_ids": [], "expected": None, "must_abstain": True},
]


def chunks(text_value: str, *, size: int = 220, overlap: int = 55) -> list[str]:
    words = str(text_value or "").split()
    if not words:
        return []
    step = size - overlap
    out = [words[start:start + size] for start in range(0, len(words), step)]
    if len(out) > 1 and len(out[-1]) < 60:
        tail = out.pop()
        out[-1] = (out[-1] + tail)[-size:]
    return [" ".join(part) for part in out]


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dotenv_values(API_ROOT.parent / ".env")
    url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    if not url:
        raise RuntimeError("owned database unavailable")
    gold_ids = sorted({doc_id for q in QUESTIONS for doc_id in q.get("gold_doc_ids", [])})
    stmt = text("""
        WITH negatives AS (
          SELECT id FROM company_docs
          WHERE content IS NOT NULL AND length(content) >= 5000
            AND section IN ('ITEM_7_MDA','ITEM_2_MDA_10Q','ITEM_1A_RISK_FACTORS')
            AND id NOT IN :gold_ids
          ORDER BY CASE WHEN symbol IN ('AAPL','NVDA','META') THEN 0 ELSE 1 END,
                   published_at DESC NULLS LAST, id
          LIMIT 90
        )
        SELECT id,symbol,doc_type,section,title,published_at,source_url,content,doc_hash
        FROM company_docs WHERE id IN (SELECT id FROM negatives) OR id IN :gold_ids
        ORDER BY id
    """).bindparams(bindparam("gold_ids", expanding=True))
    engine = create_engine(str(url), connect_args={"connect_timeout": 10})
    with engine.connect() as connection:
        documents = [dict(row) for row in connection.execute(stmt, {"gold_ids": gold_ids}).mappings()]
    by_id = {int(doc["id"]): doc for doc in documents}
    failures = []
    for question in QUESTIONS:
        for raw_id, terms in question.get("support_terms", {}).items():
            doc_id = int(raw_id)
            content = " ".join(str(by_id.get(doc_id, {}).get("content") or "").split()).lower()
            for term in terms:
                if " ".join(term.split()).lower() not in content:
                    failures.append(f"{question['id']}:{doc_id}:{term}")
    if failures:
        raise RuntimeError("support sanity failed: " + "; ".join(failures))
    passages = []
    for doc in documents:
        for index, passage in enumerate(chunks(doc["content"])):
            passages.append({
                "passage_id": f"{doc['id']}:{index}", "doc_id": int(doc["id"]),
                "symbol": doc["symbol"], "doc_type": doc["doc_type"],
                "section": doc["section"], "published_at": str(doc.get("published_at")),
                "text": passage,
            })
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v15_hard_benchmark_private", "created_at": created_at, "questions": QUESTIONS, "documents": documents, "passages": passages}
    raw = json.dumps(private, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    private_path = PRIVATE / "hard-benchmark-v1.json"
    private_path.write_bytes(raw)
    classes = Counter(q["class"] for q in QUESTIONS)
    passage_lengths = [len(p["text"].split()) for p in passages]
    expected_values = [float(value) for q in QUESTIONS for value in q.get("expected_numbers", []) if not (1900 <= float(value) <= 2100)]
    def passage_sample(passage: dict) -> dict:
        return {
            "passage_id": passage["passage_id"], "doc_id": passage["doc_id"],
            "symbol": passage["symbol"], "published_at": passage["published_at"],
            "word_count": len(passage["text"].split()), "text_prefix": passage["text"][:160],
        }
    public = {
        "artifact": "hf_v15_hard_benchmark_receipt", "created_at": created_at,
        "benchmark_sha256": sha256_bytes(raw), "question_count": len(QUESTIONS),
        "question_classes": dict(sorted(classes.items())), "answerable_count": sum(not q.get("must_abstain") for q in QUESTIONS),
        "abstention_count": sum(bool(q.get("must_abstain")) for q in QUESTIONS),
        "issuer_count": len({q["symbol"] for q in QUESTIONS}), "document_count": len(documents),
        "passage_count": len(passages), "support_term_checks": sum(len(v) for q in QUESTIONS for v in q.get("support_terms", {}).values()),
        "support_term_failures": failures, "rights": "OWNER_RESEARCH_USE",
        "content_sanity": {
            "first_two_passages": [passage_sample(p) for p in passages[:2]],
            "last_two_passages": [passage_sample(p) for p in passages[-2:]],
            "passage_words": {"min": min(passage_lengths), "median": statistics.median(passage_lengths), "max": max(passage_lengths)},
            "symbols": dict(sorted(Counter(p["symbol"] for p in passages).items())),
            "expected_numeric_values": {"count": len(expected_values), "min": min(expected_values), "max": max(expected_values), "negative": sum(v < 0 for v in expected_values), "zero": sum(v == 0 for v in expected_values), "positive": sum(v > 0 for v in expected_values)},
            "unit_interpretation": {"percent": "percentage points unless the question explicitly requests growth", "million": "USD millions", "billion": "USD billions"},
        },
        "limitations": ["TWO_ISSUER_ANSWERABLE_CORE", "RECONSTRUCTED_FILING_TEXT", "OPERATIONAL_QA_NOT_INVESTMENT_SKILL"],
        "authority": {"research_evaluation": True, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    out = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(out)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": sha256_bytes(out), **public}, sort_keys=True))


if __name__ == "__main__":
    main()
