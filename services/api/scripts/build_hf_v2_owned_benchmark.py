#!/usr/bin/env python3
"""Build the frozen owner-controlled filing benchmark for HF Programs V2."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import bindparam, create_engine, text

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import sha256_bytes  # noqa: E402


PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v2"
QUESTIONS = [
    {"id": "Q01", "symbol": "AAPL", "doc_id": 7319, "question": "When does Apple's fiscal year end?", "answer": "the last Saturday of September", "required_terms": ["last saturday", "september"], "gold_span": "ends on the last Saturday of September"},
    {"id": "Q02", "symbol": "AAPL", "doc_id": 7319, "question": "Which operating system is the iPhone line based on?", "answer": "iOS", "required_terms": ["ios"], "gold_span": "based on its iOS operating system"},
    {"id": "Q03", "symbol": "AMZN", "doc_id": 7333, "question": "What four principles does Amazon say guide it?", "answer": "customer obsession, passion for invention, commitment to operational excellence, and long-term thinking", "required_terms": ["customer obsession", "invention", "operational excellence", "long-term thinking"], "gold_span": "customer obsession rather than competitor focus, passion for invention, commitment to operational excellence, and long-term thinking"},
    {"id": "Q04", "symbol": "AMZN", "doc_id": 7333, "question": "Which primary customer groups does Amazon say it serves?", "answer": "consumers, sellers, developers, enterprises, content creators, advertisers, and employees", "required_terms": ["consumers", "sellers", "developers", "enterprises", "content creators", "advertisers", "employees"], "gold_span": "consumers, sellers, developers, enterprises, content creators, advertisers, and employees"},
    {"id": "Q05", "symbol": "GOOGL", "doc_id": 7286, "question": "What share of Alphabet's 2025 total revenue came from online advertising?", "answer": "more than 70%", "required_terms": ["more than 70%"], "gold_span": "more than 70% of total revenues from online advertising in 2025"},
    {"id": "Q06", "symbol": "GOOGL", "doc_id": 7373, "question": "How does Alphabet describe its reportable business groupings?", "answer": "Google Services, Google Cloud, and Other Bets", "required_terms": ["google services", "google cloud", "other bets"], "gold_span": "Google Services and Google Cloud, and all non-Google businesses collectively as Other Bets"},
    {"id": "Q07", "symbol": "META", "doc_id": 7391, "question": "What mission does Meta state in its filing?", "answer": "to build the future of human connection and the technology that makes it possible", "required_terms": ["future of human connection", "technology", "possible"], "gold_span": "Our mission is to build the future of human connection and the technology that makes it possible"},
    {"id": "Q08", "symbol": "META", "doc_id": 7391, "question": "Through which device categories does Meta say its products enable people to connect and share?", "answer": "mobile devices, personal computers, virtual reality headsets, and AI glasses", "required_terms": ["mobile devices", "personal computers", "virtual reality", "ai glasses"], "gold_span": "mobile devices, personal computers, virtual reality (VR) headsets, and AI glasses"},
    {"id": "Q09", "symbol": "MSFT", "doc_id": 7393, "question": "What mission does Microsoft state in its filing?", "answer": "to empower every person and every organization on the planet to achieve more", "required_terms": ["empower every person", "every organization", "achieve more"], "gold_span": "empower every person and every organization on the planet to achieve more"},
    {"id": "Q10", "symbol": "MSFT", "doc_id": 7393, "question": "Which three broad technology areas does Microsoft say it focuses on?", "answer": "cloud computing, productivity and collaboration, and personal computing", "required_terms": ["cloud computing", "productivity", "collaboration", "personal computing"], "gold_span": "cloud computing, productivity and collaboration, and personal computing"},
    {"id": "Q11", "symbol": "NVDA", "doc_id": 7405, "question": "What foundational development platform does NVIDIA say runs on all NVIDIA GPUs?", "answer": "NVIDIA CUDA", "required_terms": ["nvidia cuda"], "gold_span": "NVIDIA CUDA development platform that runs on all NVIDIA GPUs"},
    {"id": "Q12", "symbol": "NVDA", "doc_id": 7405, "question": "Which computationally intensive workloads does NVIDIA list for its accelerated-computing stack?", "answer": "AI model training and inference, data analytics, scientific computing, robotics, and 3D graphics", "required_terms": ["model training", "inference", "data analytics", "scientific computing", "robotics", "3d graphics"], "gold_span": "model training and inference, data analytics, scientific computing, robotics, and 3D graphics"},
    {"id": "Q13", "symbol": "MSFT", "doc_id": 7297, "question": "How does Microsoft describe the range of competitors it faces?", "answer": "from diversified global companies to small specialized firms", "required_terms": ["diversified global companies", "small", "specialized firms"], "gold_span": "diversified global companies with significant research and development resources to small, specialized firms"},
    {"id": "Q14", "symbol": "NVDA", "doc_id": 7303, "question": "Which supply-related risks does NVIDIA summarize?", "answer": "long manufacturing lead times, uncertain supply and capacity availability, and failure to estimate customer demand", "required_terms": ["long manufacturing lead times", "uncertain supply", "capacity availability", "estimate customer"], "gold_span": "Long manufacturing lead times and uncertain supply and capacity availability, combined with a failure to estimate customer"},
    {"id": "Q15", "symbol": "GOOGL", "doc_id": 7286, "question": "Which changes does Alphabet say could harm its advertising business?", "answer": "reduced advertiser spending, loss of partners, shifts in online advertising, evolving formats, and ad-blocking or personalization-affecting technologies", "required_terms": ["reduced spending", "loss of partners", "shifts in online advertising", "advertising formats", "block ads"], "gold_span": "Reduced spending by advertisers, a loss of partners, shifts in online advertising, new and evolving advertising formats, or new or existing technologies that block ads"},
    {"id": "Q16", "symbol": "AAPL", "doc_id": None, "question": "What exact percentage of Apple's 2025 revenue came from the iPhone 17 Air?", "answer": None, "required_terms": [], "must_abstain": True},
    {"id": "Q17", "symbol": "META", "doc_id": None, "question": "What exact percentage of Meta's 2025 revenue came from AI glasses?", "answer": None, "required_terms": [], "must_abstain": True},
    {"id": "Q18", "symbol": "NVDA", "doc_id": None, "question": "On what exact calendar date was CUDA first invented?", "answer": None, "required_terms": [], "must_abstain": True},
]


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dotenv_values(API_ROOT.parent / ".env")
    url = env.get("NEON_CONN_STR") or env.get("DATABASE_URL")
    if not url:
        raise RuntimeError("owned database unavailable")
    engine = create_engine(str(url), connect_args={"connect_timeout": 10})
    gold_ids = sorted({int(q["doc_id"]) for q in QUESTIONS if q.get("doc_id")})
    stmt = text("""
        WITH negatives AS (
          SELECT id FROM company_docs
          WHERE section IN ('ITEM_1_BUSINESS','ITEM_1A_RISK_FACTORS','ITEM_7_MDA','ITEM_2_MDA_10Q')
            AND content IS NOT NULL AND length(content) >= 900
            AND id NOT IN :gold_ids
          ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST, id
          LIMIT 600
        )
        SELECT id,symbol,doc_type,section,title,published_at,source_url,content,doc_hash
        FROM company_docs WHERE id IN (SELECT id FROM negatives) OR id IN :gold_ids
        ORDER BY id
    """).bindparams(bindparam("gold_ids", expanding=True))
    with engine.connect() as connection:
        docs = [dict(row) for row in connection.execute(stmt, {"gold_ids": gold_ids}).mappings()]
    by_id = {int(doc["id"]): doc for doc in docs}
    failures = []
    for question in QUESTIONS:
        doc_id = question.get("doc_id")
        if doc_id and doc_id not in by_id:
            failures.append(f"{question['id']}: missing document {doc_id}")
        elif doc_id and question["gold_span"].lower() not in str(by_id[doc_id]["content"]).lower():
            failures.append(f"{question['id']}: gold span not found")
    if failures:
        raise RuntimeError("; ".join(failures))
    created_at = datetime.now(timezone.utc).isoformat()
    private = {"artifact": "hf_v2_owned_benchmark_private", "created_at": created_at, "questions": QUESTIONS, "documents": docs}
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    private_path = PRIVATE / "owned-filing-benchmark-v1.json"
    private_path.write_bytes(private_bytes)
    public = {
        "artifact": "hf_v2_owned_benchmark_receipt", "created_at": created_at,
        "question_count": len(QUESTIONS), "answerable_count": sum(not q.get("must_abstain") for q in QUESTIONS),
        "abstention_count": sum(bool(q.get("must_abstain")) for q in QUESTIONS), "document_count": len(docs),
        "symbols": sorted({q["symbol"] for q in QUESTIONS}), "gold_span_checks": sum(not q.get("must_abstain") for q in QUESTIONS), "gold_span_failures": failures,
        "benchmark_scope": "DIRECT_SINGLE_DOCUMENT_EXTRACTION_AND_SIMPLE_ABSTENTION_SMOKE_TEST",
        "private_benchmark_sha256": sha256_bytes(private_bytes),
        "source": "OWNER_CONTROLLED_NEON_COMPANY_DOCS", "rights": "OWNER_RESEARCH_USE",
        "authority": {"research_evaluation": True, "investment_alpha": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-v2-owned-benchmark-receipt-2026-08-18.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "questions": len(QUESTIONS), "documents": len(docs)}, sort_keys=True))


if __name__ == "__main__":
    main()
