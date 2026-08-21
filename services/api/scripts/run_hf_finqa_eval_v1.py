#!/usr/bin/env python3
"""Run a bounded, data-only FinQA arithmetic evaluation from a pinned upstream commit."""
from __future__ import annotations

import io
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
from anthropic import Anthropic
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import answer_equivalent, infer_unit_hint, sha256_bytes  # noqa: E402


COMMIT = "0f16e2867befa6840783e58be38c9efb9229d742"
URL = f"https://github.com/czyssrs/FinQA/archive/{COMMIT}.zip"
PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1"


def _answer(text: str) -> str:
    match = re.search(r"^\s*(?:\*\*)?ANSWER(?:\*\*)?:\s*(.+)$", text, re.I | re.M)
    return match.group(1).strip() if match else text.strip()


def main() -> None:
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    response = httpx.get(URL, timeout=120, follow_redirects=True)
    response.raise_for_status()
    archive_hash = sha256_bytes(response.content)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = [name for name in archive.namelist() if name.endswith("/dataset/test.json")]
        if len(names) != 1:
            raise RuntimeError("pinned FinQA test data not found uniquely")
        rows = json.loads(archive.read(names[0]))

    chosen = [rows[i] for i in range(0, len(rows), max(1, len(rows) // 20))][:20]
    env = dotenv_values(API_ROOT.parent / ".env")
    key = str(env.get("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY") or "")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY unavailable")
    model = str(os.getenv("HF_EVAL_MODEL") or "claude-haiku-4-5-20251001")
    client = Anthropic(api_key=key)
    details, input_tokens, output_tokens = [], 0, 0
    for row in chosen:
        table = "\n".join(" | ".join(map(str, line)) for line in row.get("table", []))
        context = "\n".join(map(str, row.get("pre_text", []))) + "\n" + table + "\n" + "\n".join(map(str, row.get("post_text", [])))
        prompt = (
            "Solve the financial arithmetic question using only the supplied report. "
            "Your FIRST line must be exactly ANSWER: <number or concise answer>. "
            "Do not place analysis before the answer.\n\n"
            f"QUESTION: {row['qa']['question']}\n\nREPORT:\n{context[:26000]}"
        )
        result = client.messages.create(model=model, max_tokens=180, temperature=0, messages=[{"role": "user", "content": prompt}])
        text_value = "".join(getattr(block, "text", "") for block in result.content)
        answer = _answer(text_value)
        expected = str(row["qa"].get("answer") or row["qa"]["steps"][-1]["res"])
        hint = infer_unit_hint(row["qa"]["question"] + "\n" + context[:4000])
        details.append({"id": row.get("id"), "answer": answer, "expected": expected, "unit_hint": hint, "correct": answer_equivalent(answer, expected, unit_hint=hint)})
        input_tokens += int(result.usage.input_tokens)
        output_tokens += int(result.usage.output_tokens)
    private = {"details": details}
    private_bytes = json.dumps(private, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "hf-finqa-eval-v3-private.json").write_bytes(private_bytes)
    public = {
        "artifact": "hf_finqa_eval_v3_result", "generated_at": datetime.now(timezone.utc).isoformat(),
        "predecessor_disposition": "V1_V2_REJECTED_PRIMARY_ANSWER_AMBIGUITY_FINAL_RERUN",
        "source": {"hf_repo": "ibm-research/finqa", "hf_revision": "1d0076a55b609744218081ff6ea693aefe824677", "upstream_commit": COMMIT, "archive_sha256": archive_hash, "loader_execution": False, "hf_card_license": "cc-by-4.0", "upstream_archive_license": "MIT"},
        "model": model, "sample_rule": "fixed_stride_20_from_test", "n": len(details),
        "answer_accuracy": sum(item["correct"] for item in details) / len(details),
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "private_detail_sha256": sha256_bytes(private_bytes),
        "authority": {"operations_evaluation": True, "strategy_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-finqa-eval-v3-result-2026-08-17.json"
    out.write_bytes(data)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(data), "accuracy": public["answer_accuracy"]}, sort_keys=True))


if __name__ == "__main__":
    main()
