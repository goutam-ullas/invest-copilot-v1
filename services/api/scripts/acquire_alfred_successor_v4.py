"""Execute the accepted bounded ALFRED successor reconstruction acquisition."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.alfred_successor_acquisition_v4 import (  # noqa: E402
    acquire_successor,
    load_verified_predecessor,
)
from app.fund_policy.alfred_successor_reconstruction_v4 import (  # noqa: E402
    ACCEPTANCE_SHA256,
    APPROVED_SERIES,
    DESIGN_SHA256,
    DESIGN_REVIEW_SHA256,
    V3_REPLAY_SHA256,
    V3_MANIFEST_HASH,
    ZERO_AUTHORITY,
    require_accepted_governance,
    sha256_file,
)
from app.fund_policy.raw_source_archive import (  # noqa: E402
    canonical_bytes,
    persist_raw_source_archive,
    verify_stored_raw_source_archive,
    write_raw_source_package,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
REPLAY_ARTIFACT = ROOT / "docs/fund/stage4-alfred-successor-v4-value-blind-v3-replay-2026-08-08.json"


def require_new_outputs(paths: tuple[Path, ...]) -> None:
    if any(path.expanduser().exists() for path in paths):
        raise SystemExit("refusing to overwrite sealed successor output")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrieval-batch-id", required=True)
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--private-package", type=Path, required=True)
    parser.add_argument("--private-summary", type=Path, required=True)
    parser.add_argument("--public-receipt", type=Path, required=True)
    parser.add_argument("--duplicate-delay-seconds", type=int, default=60)
    args = parser.parse_args()
    require_new_outputs((args.private_package, args.private_summary, args.public_receipt))
    if args.duplicate_delay_seconds != 60:
        raise SystemExit("successor duplicate delay must equal the frozen 60 seconds")
    require_accepted_governance(ROOT)
    if sha256_file(REPLAY_ARTIFACT) != V3_REPLAY_SHA256:
        raise SystemExit("verified value-blind replay artifact hash mismatch")
    _ensure_env()
    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("FRED_API_KEY is required")
    from app.db import get_engine

    engine = get_engine()
    with engine.connect() as conn:
        predecessor = load_verified_predecessor(conn, REPLAY_ARTIFACT)
    manifest, entries, result = acquire_successor(
        None,
        api_key,
        retrieval_batch_id=args.retrieval_batch_id,
        staging_root=args.staging_root,
        replay_artifact_path=REPLAY_ARTIFACT,
        duplicate_delay_seconds=args.duplicate_delay_seconds,
        verified_predecessor=predecessor,
    )
    package_binding = write_raw_source_package(result["package"], args.private_package)
    summary_bytes = canonical_bytes(result["summary"]) + b"\n"
    args.private_summary.parent.mkdir(parents=True, exist_ok=True)
    args.private_summary.write_bytes(summary_bytes)
    os.chmod(args.private_summary, 0o600)
    with engine.begin() as conn:
        persistence = persist_raw_source_archive(conn, manifest, entries)
        verification = verify_stored_raw_source_archive(conn, manifest["manifest_hash"])
    if not verification.get("verified"):
        raise SystemExit("sealed successor database archive verification failed")
    passes = result["summary"]["passes"]
    receipt = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_successor_reconstruction_v4_public_receipt",
        "retrieval_batch_id": args.retrieval_batch_id,
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "accepted_design_sha256": DESIGN_SHA256,
        "accepted_design_review_sha256": DESIGN_REVIEW_SHA256,
        "owner_acceptance_sha256": ACCEPTANCE_SHA256,
        "value_blind_replay_sha256": V3_REPLAY_SHA256,
        "reused_v3_manifest_hash": V3_MANIFEST_HASH,
        "approved_series": list(APPROVED_SERIES),
        "implementation_binding": {
            "reconstruction_module_sha256": sha256_file(
                ROOT / "services/api/app/fund_policy/alfred_successor_reconstruction_v4.py"
            ),
            "acquisition_module_sha256": sha256_file(
                ROOT / "services/api/app/fund_policy/alfred_successor_acquisition_v4.py"
            ),
            "replay_cli_sha256": sha256_file(
                ROOT / "services/api/scripts/replay_alfred_v3_successor_v4.py"
            ),
            "cli_sha256": sha256_file(Path(__file__).resolve()),
            "reconstruction_tests_sha256": sha256_file(
                ROOT / "services/api/tests/test_alfred_successor_reconstruction_v4.py"
            ),
            "acquisition_tests_sha256": sha256_file(
                ROOT / "services/api/tests/test_alfred_successor_acquisition_v4.py"
            ),
            "replay_tests_sha256": sha256_file(
                ROOT / "services/api/tests/test_replay_alfred_v3_successor_v4.py"
            ),
            "raw_archive_dependency_sha256": sha256_file(
                ROOT / "services/api/app/fund_policy/raw_source_archive.py"
            ),
            "raw_archive_schema_sha256": sha256_file(
                ROOT / "services/api/app/migrations/versions/v20260806_0250_fund_raw_source_archives.py"
            ),
        },
        "pass_evidence": [
            {
                "pass": item["pass"],
                "all_series_complete": item["all_series_complete"],
                "semantic_sha256": item["semantic_sha256"],
                "raw_response_fingerprint_sha256": item["raw_response_fingerprint_sha256"],
                "raw_response_count": item["raw_response_count"],
                "series": [
                    {
                        "series_id": series["series_id"],
                        "status": series["status"],
                        "semantic_sha256": series.get("semantic_sha256"),
                        "vintage_count": series.get("vintage_count"),
                        "output_row_counts": series.get("output_row_counts"),
                        "reconciliation_passed": series.get("reconciliation", {}).get("passed", False),
                        "error_category": series.get("error_category"),
                    }
                    for series in item["series"]
                ],
            }
            for item in passes
        ],
        "duplicate_semantic_match": result["summary"]["duplicate_semantic_match"],
        "duplicate_exact_raw_response_match": result["summary"]["duplicate_exact_raw_response_match"],
        "series_duplicate_evidence": result["summary"]["series_duplicate_evidence"],
        "raw_archive": {
            "manifest_hash": manifest["manifest_hash"],
            "payload_count": manifest["payload_count"],
            "total_content_length": manifest["total_content_length"],
            "package_file_sha256": package_binding["package_file_sha256"],
            "database_persisted": persistence["verified"],
            "database_verified": verification["verified"],
        },
        "private_summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "authority": {"research_only_reacquisition_completed": True, **ZERO_AUTHORITY},
    }
    args.public_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.public_receipt.write_bytes(canonical_bytes(receipt) + b"\n")
    print(
        json.dumps(
            {
                "manifest_hash": manifest["manifest_hash"],
                "receipt_sha256": sha256_file(args.public_receipt),
                "duplicate_match": receipt["duplicate_exact_raw_response_match"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
