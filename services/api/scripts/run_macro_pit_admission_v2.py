"""Fresh successor runner for the remediated macro PIT admission assessment."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import macro_pit_admission_v2 as core
from scripts import run_macro_pit_admission_v1 as base

_BASE_STATE = base._state
_BASE_RECEIPT = base._receipt


ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = ROOT / "services/api/app/fund_policy/macro_pit_admission_v2.py"
RUNNER_PATH = Path(__file__).resolve()
TESTS_PATH = ROOT / "services/api/tests/test_macro_pit_admission_v2.py"
INHERITED_PATHS = (
    ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py",
    ROOT / "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py",
    ROOT / "services/api/scripts/run_macro_pit_admission_v1.py",
)
IMPLEMENTATION_REVIEW_PATH = ROOT / "docs/fund/macro-pit-feature-admission-v2-implementation-independent-review-2026-08-11.json"
ACCOUNT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
LOCK_PATH = ACCOUNT_ROOT / "macro-pit-admission-v2.run-state.json"
TEMP_DIRECTORY = ACCOUNT_ROOT / ".macro-pit-admission-v2.tmp"
FINAL_DIRECTORY = ACCOUNT_ROOT / "macro-pit-admission-v2"
PUBLIC_RECEIPT = ROOT / "docs/fund/macro-pit-feature-admission-v2-public-terminal-receipt-2026-08-11.json"


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def implementation_binding() -> tuple[str, str, dict[str, str]]:
    files = {
        "services/api/app/fund_policy/macro_pit_admission_v2.py": _hash_file(MODULE_PATH),
        "services/api/scripts/run_macro_pit_admission_v2.py": _hash_file(RUNNER_PATH),
        "services/api/tests/test_macro_pit_admission_v2.py": _hash_file(TESTS_PATH),
    }
    files.update({str(path.relative_to(ROOT)): _hash_file(path) for path in INHERITED_PATHS})
    production = {key: files[key] for key in sorted(files) if "/tests/" not in key}
    return core.sha256_bytes(core.canonical_bytes(production)), files[str(TESTS_PATH.relative_to(ROOT))], files


def require_implementation_review(files: Mapping[str, str]) -> str:
    raw = IMPLEMENTATION_REVIEW_PATH.read_bytes()
    review = json.loads(raw)
    expected = {
        "artifact": "macro_pit_feature_admission_v2_implementation_independent_review",
        "schema_version": "2.0",
        "terminal_contract_sha256": core.CONTRACT_CHAIN[-1][1],
        "contract_review_sha256": core.CONTRACT_REVIEW[1],
        "reviewed_files": {path: files[path] for path in sorted(files)},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    if raw != core.canonical_bytes(review) or review != expected:
        raise base.MacroPITRunnerError("successor implementation review activation gate failed")
    return core.sha256_bytes(raw)


def _state(run_identity: str, state: str, inputs: tuple[tuple[str, str], ...], **extra: Any) -> dict[str, Any]:
    result = _BASE_STATE(run_identity, state, inputs, **extra)
    result["artifact"] = "macro_pit_feature_admission_v2_run_state"
    result["schema_version"] = "2.0"
    return result


def _receipt(**kwargs: Any) -> dict[str, Any]:
    result = _BASE_RECEIPT(**kwargs)
    result["artifact"] = "macro_pit_feature_admission_v2_public_terminal_receipt"
    result["schema_version"] = "2.0"
    result["predecessor_public_receipt_sha256"] = "65f8dbd3dd73be74ebaffc79f33b7d1eed011fee5b747b0f958a2cc272e99278"
    return result


def configure_successor() -> None:
    base.core = core
    base.MODULE_PATH = MODULE_PATH
    base.RUNNER_PATH = RUNNER_PATH
    base.TESTS_PATH = TESTS_PATH
    base.IMPLEMENTATION_REVIEW_PATH = IMPLEMENTATION_REVIEW_PATH
    base.LOCK_PATH = LOCK_PATH
    base.TEMP_DIRECTORY = TEMP_DIRECTORY
    base.FINAL_DIRECTORY = FINAL_DIRECTORY
    base.PUBLIC_RECEIPT = PUBLIC_RECEIPT
    base.implementation_binding = implementation_binding
    base._require_implementation_review = require_implementation_review
    base._state = _state
    base._receipt = _receipt


def main() -> None:
    configure_successor()
    base.main()


if __name__ == "__main__":
    main()
