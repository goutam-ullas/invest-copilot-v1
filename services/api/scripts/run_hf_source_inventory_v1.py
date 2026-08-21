#!/usr/bin/env python3
"""Pin and inspect the exact public repositories in V13's initial source set."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from app.fund_policy.hf_research import canonical_repo_record, sha256_bytes  # noqa: E402


REPOS = [
    ("dataset", "PatronusAI/financebench"),
    ("dataset", "ibm-research/finqa"),
    ("dataset", "ZipLime/sec-fundamentals-pit"),
    ("dataset", "StockAlloy/filedfact-passages"),
    ("space", "FinanceMTEB/FinMTEB"),
    ("model", "sentence-transformers/all-MiniLM-L6-v2"),
    ("model", "nlpaueb/sec-bert-base"),
    ("model", "ProsusAI/finbert"),
    ("model", "amazon/chronos-2"),
    ("model", "google/timesfm-2.0-500m-pytorch"),
    ("model", "Salesforce/moirai-1.0-R-base"),
]


def main() -> None:
    records = []
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for kind, repo_id in REPOS:
            plural = {"dataset": "datasets", "model": "models", "space": "spaces"}[kind]
            response = client.get(f"https://huggingface.co/api/{plural}/{repo_id}")
            response.raise_for_status()
            record = canonical_repo_record(response.json(), kind=kind)
            record["admission"] = "HOLD" if not record["license"] else "DISCOVERY_ONLY"
            record["hold_reason"] = "LICENSE_NOT_DECLARED" if not record["license"] else None
            records.append(record)

    payload = {
        "artifact": "hf_source_inventory_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "authority": {"research_only": True, "allocation": False, "deployment": False, "orders": False, "trades": False},
        "records": records,
        "upstream": {
            "finqa_git_commit": "0f16e2867befa6840783e58be38c9efb9229d742",
            "finqa_upstream_archive_license": "MIT",
            "finqa_hf_card_license": "cc-by-4.0",
            "finqa_hf_loader_is_executable": True,
        },
        "dispositions": {
            "ProsusAI/finbert": "HOLD_LICENSE_NOT_DECLARED",
            "ibm-research/finqa": "DATA_ONLY_FROM_PINNED_UPSTREAM_NO_HF_LOADER_EXECUTION",
            "Salesforce/moirai-1.0-R-base": "INTERNAL_RESEARCH_ONLY_CC_BY_NC_4_0",
            "PatronusAI/financebench": "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE_CC_BY_NC_4_0",
            "StockAlloy/filedfact-passages": "LEGAL_OR_PERMISSION_REVIEW_REQUIRED_BEFORE_FURTHER_FUND_OR_PRODUCT_USE_CC_BY_NC_4_0",
            "FinanceMTEB/FinMTEB": "BENCHMARK_INVENTORIED_FULL_64_TASK_RUN_HELD_PENDING_PER_DATASET_RIGHTS",
        },
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
    out = ROOT / "docs" / "fund" / "hf-source-inventory-v1-2026-08-17.json"
    out.write_bytes(canonical)
    print(json.dumps({"path": str(out), "sha256": sha256_bytes(canonical), "records": len(records)}, sort_keys=True))


if __name__ == "__main__":
    main()
