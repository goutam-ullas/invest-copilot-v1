#!/usr/bin/env python3
"""Build the bounded D3 compatibility evidence after a shared-path overwrite."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/execution-data"
SOURCE = PRIVATE / "d3-contract-discovery-recovery-v1.json"
SOURCE_SUMMARY = PRIVATE / "d3-contract-discovery-recovery-summary-v1.json"
OLD_SUMMARY = PRIVATE / "ibkr-contract-discovery-summary.json"
OWNER_ATTESTATION = ROOT / "docs/fund/stage2-ibkr-gateway-read-only-owner-attestation-2026-08-05.json"
REPLACEMENT = PRIVATE / "d3-contract-discovery-compatibility-v1.json"
MANIFEST = PRIVATE / "ibkr-contract-discovery.semantic-recovery.json"
EXPECTED_REFERENCE = (
    "services/api/.fund-account-truth/pilot_project_owner_personal_fund/"
    "execution-data/ibkr-contract-discovery.json"
)
EXPECTED_SHA256 = "481b0ef1ff69ac7a9256020fc1756349136cf1069e07e48e899a519b0fd32143"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reference(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def main() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    source_summary = json.loads(SOURCE_SUMMARY.read_text(encoding="utf-8"))
    old_summary = json.loads(OLD_SUMMARY.read_text(encoding="utf-8"))
    owner_attestation = json.loads(OWNER_ATTESTATION.read_text(encoding="utf-8"))
    if any((
        source_summary.get("private_payload_sha256") != _sha256(SOURCE),
        source_summary.get("result_counts") != old_summary.get("result_counts"),
        source_summary.get("lineage") != old_summary.get("lineage"),
        old_summary.get("private_payload_sha256") != EXPECTED_SHA256,
    )):
        raise ValueError("fresh discovery does not reproduce the accepted D3 semantics")

    replacement = json.loads(json.dumps(source))
    replacement["generated_at"] = old_summary["generated_at"]
    replacement["read_only_attestation"]["attested_at"] = owner_attestation["attested_at"]
    REPLACEMENT.write_text(json.dumps(replacement, indent=2, sort_keys=True) + "\n")
    REPLACEMENT.chmod(0o600)

    manifest = {
        "schema_version": "1.0",
        "artifact": "ibkr_contract_discovery_semantic_recovery",
        "expected_reference": EXPECTED_REFERENCE,
        "expected_sha256": EXPECTED_SHA256,
        "replacement_reference": _reference(REPLACEMENT),
        "replacement_sha256": _sha256(REPLACEMENT),
        "reacquisition_reference": _reference(SOURCE),
        "reacquisition_sha256": _sha256(SOURCE),
        "reacquisition_summary_reference": _reference(SOURCE_SUMMARY),
        "reacquisition_summary_sha256": _sha256(SOURCE_SUMMARY),
        "reason": "parallel_v22_research_overwrote_shared_private_discovery_path",
        "controls": {
            "semantic_equivalence_only": True,
            "account_requests_permitted": False,
            "market_data_requests_permitted": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    MANIFEST.chmod(0o600)
    print(json.dumps({
        "replacement_sha256": manifest["replacement_sha256"],
        "manifest_sha256": _sha256(MANIFEST),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
