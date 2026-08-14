"""Fixed, review-gated entry point for offline macro PIT materialization."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.fund_policy.macro_pit_archive_materializer_v1 import (
    PackageContract,
    bound_extraction_plan,
    claim_run_state,
    materialize_package,
    recover_publication,
    sha256_file,
    validate_implementation_review,
)

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/alfred-research/stage4-alfred-research-v3-package.json"
BUNDLE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/alfred-v4-failure-diagnostic/stage4-alfred-v4-predecessor-provenance-bundle.json"
PRIVATE_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/macro-pit-source-v1"
PUBLIC_RECEIPT = ROOT / "docs/fund/macro-pit-archive-materializer-v1-public-receipt-2026-08-11.json"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/macro-pit-archive-materializer-v1-implementation-independent-review-2026-08-11.json"
RUN_STATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/macro-pit-archive-materializer-v1-run-state.json"
BUNDLE_SHA256 = "7b4042a0cd2949a78ad4a41a3aaadb72d3d8aa1a8151369ca49131a62a23c2aa"
CONTRACT = PackageContract(
    "ae9b909b9b686c6698286db73043515f4f16e299fcd09e4afdd28c5e2973e401",
    675_036_570,
    "634d61831a4f2fb0fbd75c84cf6c1357ab6130dab2becc730a4655f64ab1c546",
    758,
    504_655_767,
)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _require_review() -> None:
    reviewed = {
        "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py": sha256_file(
            ROOT / "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py"),
        "services/api/scripts/materialize_macro_pit_archive_v1.py": sha256_file(Path(__file__)),
        "services/api/tests/test_macro_pit_archive_materializer_v1.py": sha256_file(
            ROOT / "services/api/tests/test_macro_pit_archive_materializer_v1.py"),
    }
    helpers = {
        "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py": sha256_file(
            ROOT / "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py"),
        "services/api/app/fund_policy/macro_pit_admission_v1.py": sha256_file(
            ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py"),
        "services/api/app/fund_policy/raw_source_archive.py": sha256_file(
            ROOT / "services/api/app/fund_policy/raw_source_archive.py"),
    }
    validate_implementation_review(IMPLEMENTATION_REVIEW.read_bytes(), reviewed, helpers)


def main() -> None:
    _require_review()
    bundle = BUNDLE.read_bytes()
    if _sha256(bundle) != BUNDLE_SHA256:
        raise RuntimeError("private bundle binding differs")
    plan = bound_extraction_plan(bundle)
    identity = {"run_id": "macro-pit-archive-materializer-v1-2026-08-11",
                "package_sha256": CONTRACT.file_sha256,
                "manifest_sha256": CONTRACT.manifest_hash,
                "bundle_sha256": BUNDLE_SHA256,
                "private_root": str(PRIVATE_ROOT.relative_to(ROOT)),
                "public_receipt": str(PUBLIC_RECEIPT.relative_to(ROOT))}
    fresh = claim_run_state(RUN_STATE, identity)
    if PRIVATE_ROOT.exists() and not PRIVATE_ROOT.is_symlink():
        recover_publication(PRIVATE_ROOT, PUBLIC_RECEIPT, plan, CONTRACT)
        return
    if not fresh:
        raise RuntimeError("run authority was consumed without a recoverable final root")
    materialize_package(PACKAGE, PRIVATE_ROOT, PUBLIC_RECEIPT, plan, CONTRACT)


if __name__ == "__main__":
    main()
