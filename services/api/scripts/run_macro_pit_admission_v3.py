"""Fresh v3 successor runner for the exact pass-neutralization remediation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import macro_pit_admission_v2 as core
from scripts import run_macro_pit_admission_v1 as engine


ROOT = Path(__file__).resolve().parents[3]
RUNNER_PATH = Path(__file__).resolve()
TESTS_PATHS = (
    ROOT / "services/api/tests/test_macro_pit_admission_v2.py",
    ROOT / "services/api/tests/test_macro_pit_admission_v3.py",
)
BEHAVIOR_PATHS = (
    ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py",
    ROOT / "services/api/app/fund_policy/macro_pit_admission_v2.py",
    ROOT / "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py",
    ROOT / "services/api/scripts/run_macro_pit_admission_v1.py",
    ROOT / "services/api/scripts/run_macro_pit_admission_v2.py",
    RUNNER_PATH,
)
IMPLEMENTATION_REVIEW_PATH = ROOT / "docs/fund/macro-pit-feature-admission-v3-implementation-independent-review-2026-08-11.json"
ACCOUNT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
LOCK_PATH = ACCOUNT_ROOT / "macro-pit-admission-v3.run-state.json"
TEMP_DIRECTORY = ACCOUNT_ROOT / ".macro-pit-admission-v3.tmp"
FINAL_DIRECTORY = ACCOUNT_ROOT / "macro-pit-admission-v3"
PUBLIC_RECEIPT = ROOT / "docs/fund/macro-pit-feature-admission-v3-public-terminal-receipt-2026-08-11.json"
_ENGINE_STATE = engine._state
_ENGINE_RECEIPT = engine._receipt


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def implementation_binding() -> tuple[str, str, dict[str, str]]:
    paths = (*BEHAVIOR_PATHS, *TESTS_PATHS)
    files = {str(path.relative_to(ROOT)): _hash_file(path) for path in paths}
    production = {key: files[key] for key in sorted(files) if "/tests/" not in key}
    tests = {key: files[key] for key in sorted(files) if "/tests/" in key}
    return core.sha256_bytes(core.canonical_bytes(production)), core.sha256_bytes(core.canonical_bytes(tests)), files


def require_implementation_review(files: Mapping[str, str]) -> str:
    raw = IMPLEMENTATION_REVIEW_PATH.read_bytes()
    review = json.loads(raw)
    expected = {
        "artifact": "macro_pit_feature_admission_v3_implementation_independent_review",
        "schema_version": "3.0",
        "terminal_contract_sha256": core.CONTRACT_CHAIN[-1][1],
        "contract_review_sha256": core.CONTRACT_REVIEW[1],
        "reviewed_files": {path: files[path] for path in sorted(files)},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    if raw != core.canonical_bytes(review) or review != expected:
        raise engine.MacroPITRunnerError("v3 implementation review activation gate failed")
    return core.sha256_bytes(raw)


def _state(run_identity: str, state: str, inputs: tuple[tuple[str, str], ...], **extra: Any) -> dict[str, Any]:
    result = _ENGINE_STATE(run_identity, state, inputs, **extra)
    result.update({"artifact": "macro_pit_feature_admission_v3_run_state", "schema_version": "3.0"})
    return result


def _receipt(**kwargs: Any) -> dict[str, Any]:
    result = _ENGINE_RECEIPT(**kwargs)
    result.update({
        "artifact": "macro_pit_feature_admission_v3_public_terminal_receipt",
        "schema_version": "3.0",
        "predecessor_failed_receipt_sha256": "73d34ddb2d0a91c2590b14c69c773b37debc2f0b588889c22ca7c63764bd01a5",
    })
    return result


def configure_successor() -> None:
    engine.core = core
    engine.MODULE_PATH = ROOT / "services/api/app/fund_policy/macro_pit_admission_v2.py"
    engine.RUNNER_PATH = RUNNER_PATH
    engine.TESTS_PATH = TESTS_PATHS[-1]
    engine.IMPLEMENTATION_REVIEW_PATH = IMPLEMENTATION_REVIEW_PATH
    engine.LOCK_PATH, engine.TEMP_DIRECTORY = LOCK_PATH, TEMP_DIRECTORY
    engine.FINAL_DIRECTORY, engine.PUBLIC_RECEIPT = FINAL_DIRECTORY, PUBLIC_RECEIPT
    engine.implementation_binding = implementation_binding
    engine._require_implementation_review = require_implementation_review
    engine._state, engine._receipt = _state, _receipt


def main() -> None:
    configure_successor()
    engine.main()


if __name__ == "__main__":
    main()
