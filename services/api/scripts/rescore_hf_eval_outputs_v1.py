#!/usr/bin/env python3
"""Re-score preserved HF evaluation outputs after the primary-answer correction."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import answer_equivalent, sha256_bytes  # noqa: E402


PRIVATE = API_ROOT / ".fund-runtime" / "hf-research-v1"
EXPECTED_INPUTS = {
    "hf-eval-v4-private.json": "7e95af6d99ff955449c7c75b73af156e0bc92337e3a687b6d032393204c6bcc9",
    "hf-eval-v4-result-2026-08-17.json": "c700f85a9fef23317c23ca7703cf757fa8e3865edee8809290fffe63a9ccd5c7",
    "hf-finqa-eval-v3-private.json": "8873861c09b90316eb2aec2fdeb4135a6bdf7f6bb2789eb8a218a0bf9bf57c2b",
    "hf-finqa-eval-v3-result-2026-08-17.json": "c2db55c83a87a951999471e15d9b2e24cce8e2b7a5929ae951932eb7624339f1",
}


def _read_bound(path: Path) -> dict:
    data = path.read_bytes()
    expected = EXPECTED_INPUTS[path.name]
    actual = sha256_bytes(data)
    if actual != expected:
        raise RuntimeError(f"input hash mismatch for {path.name}: {actual}")
    return json.loads(data)


def _write(public: dict, name: str) -> None:
    data = json.dumps(public, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    path = ROOT / "docs" / "fund" / name
    path.write_bytes(data)
    print(json.dumps({"path": str(path), "sha256": sha256_bytes(data), "accuracy": public.get("answer_accuracy") or public.get("bounded_llm_evaluation", {}).get("answer_accuracy")}, sort_keys=True))


def main() -> None:
    finance_private = _read_bound(PRIVATE / "hf-eval-v4-private.json")
    finance_source = _read_bound(ROOT / "docs" / "fund" / "hf-eval-v4-result-2026-08-17.json")
    finance_details = finance_private["details"]
    for item in finance_details:
        item["correct"] = answer_equivalent(item["answer"], item["expected"], unit_hint=item.get("unit_hint"))
    private_bytes = json.dumps({"details": finance_details}, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "hf-eval-v5-private.json").write_bytes(private_bytes)
    finance_source["artifact"] = "hf_eval_v5_result"
    finance_source["generated_at"] = datetime.now(timezone.utc).isoformat()
    finance_source["predecessor_disposition"] = "V1_V4_REJECTED_MEASUREMENT_HARNESS_FINAL_UNIT_AWARE_RESCORE_OF_STRICT_OUTPUT"
    finance_source["source"]["use"] = "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE"
    finance_source["bounded_llm_evaluation"]["answer_accuracy"] = sum(x["correct"] for x in finance_details) / len(finance_details)
    finance_source["private_detail_sha256"] = sha256_bytes(private_bytes)
    _write(finance_source, "hf-eval-v5-result-2026-08-17.json")

    finqa_private = _read_bound(PRIVATE / "hf-finqa-eval-v3-private.json")
    finqa_source = _read_bound(ROOT / "docs" / "fund" / "hf-finqa-eval-v3-result-2026-08-17.json")
    finqa_details = finqa_private["details"]
    for item in finqa_details:
        item["correct"] = answer_equivalent(item["answer"], item["expected"], unit_hint=item.get("unit_hint"))
    private_bytes = json.dumps({"details": finqa_details}, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    (PRIVATE / "hf-finqa-eval-v4-private.json").write_bytes(private_bytes)
    finqa_source["artifact"] = "hf_finqa_eval_v4_result"
    finqa_source["generated_at"] = datetime.now(timezone.utc).isoformat()
    finqa_source["predecessor_disposition"] = "V1_V3_REJECTED_MEASUREMENT_HARNESS_FINAL_UNIT_AWARE_RESCORE_OF_STRICT_OUTPUT"
    finqa_source["source"].pop("license", None)
    finqa_source["source"]["hf_card_license"] = "cc-by-4.0"
    finqa_source["source"]["upstream_archive_license"] = "MIT"
    finqa_source["answer_accuracy"] = sum(x["correct"] for x in finqa_details) / len(finqa_details)
    finqa_source["private_detail_sha256"] = sha256_bytes(private_bytes)
    _write(finqa_source, "hf-finqa-eval-v4-result-2026-08-17.json")


if __name__ == "__main__":
    main()
