#!/usr/bin/env python3
"""Publish the V15 terminal manifest from completed public receipts."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PUBLIC = ROOT / "docs" / "fund" / "hf-v15-terminal-result-2026-08-18.json"

INPUTS = [
    "docs/fund/hf-v15-hard-benchmark-receipt-2026-08-18.json",
    "docs/fund/hf-v15-retrieval-result-2026-08-18.json",
    "docs/fund/hf-v15-haiku-result-2026-08-18.json",
    "docs/fund/hf-v15-haiku-v2-result-2026-08-18.json",
    "docs/fund/hf-v15-haiku-v3-rescore-result-2026-08-18.json",
    "docs/fund/hf-v15-haiku-v4-semantic-review-result-2026-08-18.json",
    "docs/fund/hf-v15-pit-diagnosis-result-2026-08-18.json",
    "docs/fund/hf-v15-production-evidence-coverage-2026-08-18.json",
    "docs/fund/hf-v15-hybrid-breadth-result-2026-08-18.json",
    "docs/fund/hf-v15-absolute-return-contract-design-2026-08-18.md",
]
IMPLEMENTATION = [
    "services/api/scripts/build_hf_v15_hard_benchmark.py",
    "services/api/scripts/run_hf_v15_retrieval.py",
    "services/api/scripts/run_hf_v15_haiku.py",
    "services/api/scripts/rescore_hf_v15_haiku.py",
    "services/api/scripts/run_hf_v15_pit_diagnosis.py",
    "services/api/scripts/run_hf_v15_production_coverage.py",
    "services/api/scripts/run_hf_v14_layered_architecture_audit.py",
    "services/api/scripts/publish_hf_v15_terminal.py",
    "services/api/tests/test_hf_v15_successor.py",
]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    missing = [name for name in INPUTS + IMPLEMENTATION if not (ROOT / name).is_file()]
    if missing:
        raise RuntimeError(f"terminal inputs missing: {missing}")
    receipts = {name: json.loads((ROOT / name).read_text()) for name in INPUTS if name.endswith(".json")}
    retrieval = receipts["docs/fund/hf-v15-retrieval-result-2026-08-18.json"]
    haiku = receipts["docs/fund/hf-v15-haiku-v4-semantic-review-result-2026-08-18.json"]
    pit = receipts["docs/fund/hf-v15-pit-diagnosis-result-2026-08-18.json"]
    hybrid = receipts["docs/fund/hf-v15-hybrid-breadth-result-2026-08-18.json"]
    result = {
        "artifact": "hf_v15_terminal_result", "created_at": datetime.now(timezone.utc).isoformat(),
        "input_hashes": {name: digest(ROOT / name) for name in INPUTS},
        "implementation_hashes": {name: digest(ROOT / name) for name in IMPLEMENTATION},
        "results": {
            "hard_benchmark": "COMPLETE",
            "retrieval": {"status": "NO_CHALLENGER_ADMITTED", "arms": retrieval["arms"]},
            "haiku": {"status": "REJECTED_FOR_OPERATIONAL_ADMISSION", "manual_semantic_accuracy": haiku["manual_semantic_accuracy"], "answerable_manual_semantic_accuracy": haiku["answerable_manual_semantic_accuracy"], "exact_support_passage_accuracy": haiku["exact_support_passage_accuracy"], "answerable_exact_support_passage_accuracy": haiku["answerable_exact_support_passage_accuracy"], "abstention_accuracy": haiku["abstention_accuracy"]},
            "production_evidence_coverage": "DIAGNOSTIC_ONLY_NON_QUERY_SPECIFIC",
            "pit": {"status": "PARTIAL_RECONCILIATION_QV_AND_QUALITY_HELD", "classification_by_field": pit["classification_by_field"], "context_exactness_available": False},
            "hybrid_breadth": {"status": "ASSEMBLY_CHECK_COMPLETE", "hybrid_remediation_checks_pass": hybrid.get("hybrid_remediation_checks_pass"), "operational_checks_pass": hybrid.get("operational_checks_pass"), "no_user_facing_writes": hybrid.get("no_user_facing_writes")},
            "absolute_return": "CONSTRUCTION_PREREG_FROZEN_EXECUTION_NOT_AUTHORIZED",
            "chronos_and_blind_reconcile": "PROSPECTIVE_OUTCOMES_PENDING",
        },
        "authority": {"research": True, "operational_admission": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    raw = json.dumps(result, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    PUBLIC.write_bytes(raw)
    print(json.dumps({"public_path": str(PUBLIC), "public_sha256": hashlib.sha256(raw).hexdigest(), "results": result["results"]}, sort_keys=True))


if __name__ == "__main__":
    main()
