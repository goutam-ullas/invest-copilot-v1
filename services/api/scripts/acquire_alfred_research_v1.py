"""Execute the owner-approved, research-only ALFRED acquisition."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.alfred_research_acquisition_v1 import (  # noqa: E402
    APPROVED_SERIES,
    DUPLICATE_RETRIEVAL_DELAY_SECONDS,
    acquire_approved_series,
)
from app.fund_policy.raw_source_archive import (  # noqa: E402
    canonical_bytes,
    persist_raw_source_archive,
    verify_stored_raw_source_archive,
    write_raw_source_package,
)
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
PROPOSAL = ROOT / "docs/fund/stage4-alfred-historical-publication-authority-proposal-v2-2026-08-08.json"
ACCEPTANCE = ROOT / "docs/fund/stage4-alfred-research-acquisition-owner-acceptance-2026-08-08.json"
EXPECTED_PROPOSAL_SHA256 = "a91d902b449edadc1e359adf7b663a0f59e69af27c8cf8da5b1e60106bdcb73e"
EXPECTED_ACCEPTANCE_SHA256 = "af005ccea6edd46f27c792efe58d997d189203eaffdedf588e07063a780292aa"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def public_blocked_category(message: str | None) -> str | None:
    value = message or ""
    if "HTTP 429" in value:
        return "provider_rate_limit"
    if "HTTP 5" in value:
        return "provider_server_error"
    if "count" in value or "pagination" in value:
        return "provider_count_or_pagination_semantics"
    if "reconciliation" in value or "mismatch" in value:
        return "cross_output_reconciliation_failure"
    if value:
        return "acquisition_validation_failure"
    return None


def require_new_output_paths(paths: tuple[Path, ...]) -> None:
    existing = [str(path) for path in paths if path.expanduser().exists()]
    if existing:
        raise SystemExit("refusing to overwrite existing sealed output path")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrieval-batch-id", required=True)
    parser.add_argument("--private-package", type=Path, required=True)
    parser.add_argument("--private-summary", type=Path, required=True)
    parser.add_argument("--public-receipt", type=Path, required=True)
    parser.add_argument("--duplicate-delay-seconds", type=int, default=DUPLICATE_RETRIEVAL_DELAY_SECONDS)
    args = parser.parse_args()
    require_new_output_paths((args.private_package, args.private_summary, args.public_receipt))

    if file_sha256(PROPOSAL) != EXPECTED_PROPOSAL_SHA256:
        raise SystemExit("accepted ALFRED proposal hash mismatch")
    if file_sha256(ACCEPTANCE) != EXPECTED_ACCEPTANCE_SHA256:
        raise SystemExit("owner acceptance artifact hash mismatch")
    acceptance = json.loads(ACCEPTANCE.read_text())
    if acceptance["accepted_artifact"]["sha256"] != EXPECTED_PROPOSAL_SHA256:
        raise SystemExit("owner acceptance does not bind the expected proposal")
    if tuple(acceptance["authorization"]["series"]) != APPROVED_SERIES:
        raise SystemExit("owner-approved ALFRED series scope mismatch")
    if acceptance["authorization"]["implementation"] is not True:
        raise SystemExit("owner acceptance does not authorize implementation")
    if acceptance["authorization"]["research_only_economic_value_acquisition"] is not True:
        raise SystemExit("owner acceptance does not authorize research acquisition")
    forbidden = ("feature_construction", "calibration", "selection", "allocation", "deployment", "orders", "trades")
    if any(acceptance["authorization"][key] is not False for key in forbidden):
        raise SystemExit("owner acceptance opens forbidden downstream authority")

    _ensure_env()
    api_key = os.getenv("FRED_API_KEY", "").strip()
    manifest, entries, result = acquire_approved_series(
        api_key,
        retrieval_batch_id=args.retrieval_batch_id,
        duplicate_delay_seconds=args.duplicate_delay_seconds,
    )
    package_binding = write_raw_source_package(result["package"], args.private_package)
    args.private_summary.parent.mkdir(parents=True, exist_ok=True)
    private_summary_bytes = canonical_bytes(result["summary"]) + b"\n"
    args.private_summary.write_bytes(private_summary_bytes)
    os.chmod(args.private_summary, 0o600)

    from app.db import get_engine

    with get_engine().begin() as conn:
        persistence = persist_raw_source_archive(conn, manifest, entries)
        verification = verify_stored_raw_source_archive(conn, manifest["manifest_hash"])
    if not verification["verified"]:
        raise SystemExit(f"stored raw archive failed verification: {verification}")

    passes = result["summary"]["passes"]
    series = passes[0]["series"]
    receipt = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_research_acquisition_v1_public_receipt",
        "retrieval_batch_id": args.retrieval_batch_id,
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "accepted_proposal_sha256": EXPECTED_PROPOSAL_SHA256,
        "owner_acceptance_sha256": EXPECTED_ACCEPTANCE_SHA256,
        "implementation_binding": {
            "acquisition_module_sha256": file_sha256(ROOT / "services/api/app/fund_policy/alfred_research_acquisition_v1.py"),
            "acquisition_cli_sha256": file_sha256(Path(__file__).resolve()),
            "acquisition_tests_sha256": file_sha256(ROOT / "services/api/tests/test_alfred_research_acquisition_v1.py"),
            "raw_archive_dependency_sha256": file_sha256(ROOT / "services/api/app/fund_policy/raw_source_archive.py"),
        },
        "approved_series": list(APPROVED_SERIES),
        "series_count": len(series),
        "series_evidence": [
            {
                "series_id": row["series_id"],
                "status": row["status"],
                "semantic_sha256": row.get("semantic_sha256"),
                "vintage_date_count": row.get("vintage_date_count"),
                "research_decision_date_count": row.get("research_decision_date_count"),
                "output_row_counts": row.get("output_row_counts"),
                "reconciliation_passed": row.get("reconciliation", {}).get("passed", False),
                "blocked_category": public_blocked_category(row.get("error")),
            }
            for row in series
        ],
        "pass_evidence": [
            {
                "pass": row["pass"],
                "semantic_sha256": row["semantic_sha256"],
                "raw_response_fingerprint_sha256": row["raw_response_fingerprint_sha256"],
                "raw_response_count": row["raw_response_count"],
                "all_series_complete": row["all_series_complete"],
                "series_statuses": [
                    {"series_id": item["series_id"], "status": item["status"]}
                    for item in row["series"]
                ],
            }
            for row in passes
        ],
        "duplicate_semantic_match": result["summary"]["duplicate_semantic_match"],
        "duplicate_exact_raw_response_match": result["summary"]["duplicate_exact_raw_response_match"],
        "duplicate_retrieval_delay_seconds": args.duplicate_delay_seconds,
        "calendar": result["summary"]["calendar"],
        "raw_archive": {
            "manifest_hash": manifest["manifest_hash"],
            "payload_count": manifest["payload_count"],
            "total_content_length": manifest["total_content_length"],
            "package_file_sha256": package_binding["package_file_sha256"],
            "database_persisted": persistence["verified"],
            "database_verified": verification["verified"],
        },
        "private_summary_sha256": hashlib.sha256(private_summary_bytes).hexdigest(),
        "authority": {
            "research_only_economic_value_acquisition": True,
            "historical_point_in_time_use": False,
            "feature_construction": False,
            "calibration": False,
            "selection": False,
            "allocation_deployment_orders_or_trades": False,
        },
    }
    args.public_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.public_receipt.write_bytes(canonical_bytes(receipt) + b"\n")
    print(json.dumps({"manifest_hash": manifest["manifest_hash"], "receipt_sha256": file_sha256(args.public_receipt)}, sort_keys=True))


if __name__ == "__main__":
    main()
