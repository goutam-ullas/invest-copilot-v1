"""Fixed-path fresh and publication-recovery runner for macro PIT admission v1."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import sys
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import macro_pit_admission_v1 as core  # noqa: E402
from app.fund_policy import macro_pit_archive_materializer_v1 as materializer  # noqa: E402


class MacroPITRunnerError(RuntimeError):
    """Fail-closed runner error without source values."""


ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py"
RUNNER_PATH = Path(__file__).resolve()
TESTS_PATH = ROOT / "services/api/tests/test_macro_pit_admission_v1.py"
IMPLEMENTATION_REVIEW_PATH = ROOT / "docs/fund/macro-pit-feature-admission-v1-implementation-independent-review-2026-08-11.json"
PRIVATE_BUNDLE = ROOT / core.PRIVATE_BUNDLE_PATH
SOURCE_ROOT = ROOT / core.SOURCE_ROOT
ACCOUNT_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
LOCK_PATH = ACCOUNT_ROOT / "macro-pit-admission-v1.run-state.json"
TEMP_DIRECTORY = ACCOUNT_ROOT / ".macro-pit-admission-v1.tmp"
FINAL_DIRECTORY = ACCOUNT_ROOT / "macro-pit-admission-v1"
PUBLIC_RECEIPT = ROOT / "docs/fund/macro-pit-feature-admission-v1-public-terminal-receipt-2026-08-11.json"
MATERIALIZATION_MANIFEST = SOURCE_ROOT / "materialization-manifest.json"
MATERIALIZATION_RECEIPT = ROOT / "docs/fund/macro-pit-archive-materializer-v1-public-receipt-2026-08-11.json"
MATERIALIZATION_REVIEW = ROOT / "docs/fund/macro-pit-archive-materializer-v1-implementation-independent-review-2026-08-11.json"
V3_PACKAGE_SHA256 = "ae9b909b9b686c6698286db73043515f4f16e299fcd09e4afdd28c5e2973e401"
V3_MANIFEST_SHA256 = "634d61831a4f2fb0fbd75c84cf6c1357ab6130dab2becc730a4655f64ab1c546"


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_exclusive(path: Path, payload: bytes, mode: int = 0o600) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(payload)
            destination.flush()
            os.fsync(destination.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if stat.S_IMODE(path.stat().st_mode) != mode:
        raise MacroPITRunnerError("published file mode differs")


def implementation_binding() -> tuple[str, str, dict[str, str]]:
    files = {
        "services/api/app/fund_policy/macro_pit_admission_v1.py": _hash_file(MODULE_PATH),
        "services/api/scripts/run_macro_pit_admission_v1.py": _hash_file(RUNNER_PATH),
        "services/api/tests/test_macro_pit_admission_v1.py": _hash_file(TESTS_PATH),
    }
    implementation = core.sha256_bytes(core.canonical_bytes({key: files[key] for key in sorted(files) if not key.endswith("test_macro_pit_admission_v1.py")}))
    return implementation, files["services/api/tests/test_macro_pit_admission_v1.py"], files


def _verify_governance() -> None:
    for relative, expected in (*core.CONTRACT_CHAIN, core.CONTRACT_REVIEW):
        if _hash_file(ROOT / relative) != expected:
            raise MacroPITRunnerError("governance file hash differs")


def _require_implementation_review(files: Mapping[str, str]) -> str:
    try:
        raw = IMPLEMENTATION_REVIEW_PATH.read_bytes()
        review = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MacroPITRunnerError("clean implementation review is unavailable") from exc
    if raw != core.canonical_bytes(review):
        raise MacroPITRunnerError("implementation review is not canonical")
    expected_files = {path: files[path] for path in sorted(files)}
    expected_keys = {
        "artifact", "schema_version", "terminal_contract_sha256",
        "contract_review_sha256", "reviewed_files", "severity_counts",
        "findings", "verdict",
    }
    if (
        set(review) != expected_keys
        or
        review.get("artifact") != "macro_pit_feature_admission_v1_implementation_independent_review"
        or review.get("schema_version") != "1.0"
        or review.get("terminal_contract_sha256") != core.CONTRACT_CHAIN[-1][1]
        or review.get("contract_review_sha256") != core.CONTRACT_REVIEW[1]
        or review.get("reviewed_files") != expected_files
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("findings") != []
        or review.get("verdict") != "pass"
    ):
        raise MacroPITRunnerError("implementation review activation gate failed")
    return core.sha256_bytes(raw)


def _state(run_identity: str, state: str, inputs: tuple[tuple[str, str], ...], **extra: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "macro_pit_feature_admission_v1_run_state",
        "run_identity": run_identity,
        "state": state,
        "inputs": [{"path": path, "sha256": sha} for path, sha in inputs],
        **extra,
    }


def _cas_state(expected_raw: bytes, replacement: Mapping[str, Any]) -> bytes:
    try:
        current = LOCK_PATH.read_bytes()
    except OSError as exc:
        raise MacroPITRunnerError("run-state CAS read failed") from exc
    if current != expected_raw:
        raise MacroPITRunnerError("run-state CAS predecessor differs")
    replacement_raw = core.canonical_bytes(replacement)
    temporary = LOCK_PATH.with_name(LOCK_PATH.name + ".next")
    _write_exclusive(temporary, replacement_raw)
    if LOCK_PATH.read_bytes() != expected_raw:
        temporary.unlink(missing_ok=True)
        raise MacroPITRunnerError("run-state CAS raced")
    os.replace(temporary, LOCK_PATH)
    _fsync_directory(LOCK_PATH.parent)
    return replacement_raw


def _runtime_identity() -> dict[str, str]:
    return {
        "implementation": sys.implementation.name,
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "executable_path": str(Path(sys.executable).resolve()),
        "executable_sha256": _hash_file(Path(sys.executable).resolve()),
    }


def _receipt(
    *,
    status: str,
    run_identity: str,
    implementation_sha256: str,
    tests_sha256: str,
    implementation_review_sha256: str,
    panel_sha256: str | None = None,
    lineage_sha256: str | None = None,
    summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "macro_pit_feature_admission_v1_public_terminal_receipt",
        "status": status,
        "run_identity": run_identity,
        "contract_and_implementation_hashes": {
            "contract_chain": [{"path": path, "sha256": sha} for path, sha in core.CONTRACT_CHAIN],
            "contract_review_sha256": core.CONTRACT_REVIEW[1],
            "implementation_sha256": implementation_sha256,
            "tests_sha256": tests_sha256,
            "implementation_review_sha256": implementation_review_sha256,
        },
        "input_manifest_hash": core.sha256_bytes(core.canonical_bytes({"run_identity": run_identity})),
        "series_admission_states": None if summary is None else summary["series_admission_states"],
        "per_feature_available_and_abstain_counts": None if summary is None else summary["per_feature_available_and_abstain_counts"],
        "first_and_last_available_origins": None if summary is None else summary["first_and_last_available_origins"],
        "all_four_available_origin_count": None if summary is None else summary["all_four_available_origin_count"],
        "maximum_consecutive_incomplete_origins": None if summary is None else summary["maximum_consecutive_incomplete_origins"],
        "panel_eligibility": False if summary is None else summary["panel_eligibility"],
        "private_panel_and_lineage_hashes": {"private_panel_sha256": panel_sha256, "private_lineage_sha256": lineage_sha256},
        "authority_closure": core.AUTHORITY_CLOSURE,
    }


def _publish_receipt_and_complete(
    receipt_raw: bytes,
    prior_lock_raw: bytes,
    completed_state: Mapping[str, Any],
) -> None:
    """Keep publication recoverable if the final state transition fails."""

    _write_exclusive(PUBLIC_RECEIPT, receipt_raw)
    _fsync_directory(PUBLIC_RECEIPT.parent)
    try:
        _cas_state(prior_lock_raw, completed_state)
    except BaseException:
        PUBLIC_RECEIPT.unlink(missing_ok=True)
        _fsync_directory(PUBLIC_RECEIPT.parent)
        raise


def _source_loader(logical_name: str) -> bytes:
    if "/" in logical_name or logical_name in {"", ".", ".."}:
        raise MacroPITRunnerError("bundle logical source path differs")
    path = SOURCE_ROOT / logical_name
    try:
        return path.read_bytes()
    except OSError as exc:
        raise MacroPITRunnerError("exact bundle-derived archive file is unavailable") from exc


def _preflight_materialized_tree(plan: core.LineagePlan) -> core.LineagePlan:
    """Validate identities and file metadata before the one-shot admission lock."""

    try:
        manifest_raw = MATERIALIZATION_MANIFEST.read_bytes()
        receipt_raw = MATERIALIZATION_RECEIPT.read_bytes()
        review_raw = MATERIALIZATION_REVIEW.read_bytes()
        manifest, receipt, review = map(json.loads, (manifest_raw, receipt_raw, review_raw))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MacroPITRunnerError("materialization evidence is unavailable") from exc
    if (
        manifest_raw != core.canonical_bytes(manifest)
        or receipt_raw != core.canonical_bytes(receipt)
        or review_raw != core.canonical_bytes(review)
    ):
        raise MacroPITRunnerError("materialization evidence is not canonical")
    materializer_reviewed = {
        "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py": _hash_file(ROOT / "services/api/app/fund_policy/macro_pit_archive_materializer_v1.py"),
        "services/api/scripts/materialize_macro_pit_archive_v1.py": _hash_file(ROOT / "services/api/scripts/materialize_macro_pit_archive_v1.py"),
        "services/api/tests/test_macro_pit_archive_materializer_v1.py": _hash_file(ROOT / "services/api/tests/test_macro_pit_archive_materializer_v1.py"),
    }
    materializer_helpers = {
        "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py": _hash_file(ROOT / "services/api/app/fund_policy/alfred_v4_failure_diagnostic.py"),
        "services/api/app/fund_policy/macro_pit_admission_v1.py": _hash_file(ROOT / "services/api/app/fund_policy/macro_pit_admission_v1.py"),
        "services/api/app/fund_policy/raw_source_archive.py": _hash_file(ROOT / "services/api/app/fund_policy/raw_source_archive.py"),
    }
    materializer.validate_implementation_review(review_raw, materializer_reviewed, materializer_helpers)
    manifest_sha = core.sha256_bytes(manifest_raw)
    if (
        manifest.get("artifact") != "macro_pit_archive_materialization_private_manifest"
        or manifest.get("package_sha256") != V3_PACKAGE_SHA256
        or manifest.get("package_manifest_sha256") != V3_MANIFEST_SHA256
        or receipt.get("artifact") != "macro_pit_archive_materialization_public_receipt"
        or receipt.get("status") != "COMPLETED"
        or receipt.get("package_sha256") != V3_PACKAGE_SHA256
        or receipt.get("package_manifest_sha256") != V3_MANIFEST_SHA256
        or receipt.get("private_manifest_sha256") != manifest_sha
    ):
        raise MacroPITRunnerError("materialization evidence binding differs")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise MacroPITRunnerError("materialization file manifest differs")
    by_name = {item.get("logical_name"): item for item in files if isinstance(item, dict)}
    expected = {item.logical_name: item for item in plan.bindings}
    expected.update({item.sidecar_name: item for item in plan.bindings})
    if set(by_name) != set(expected) or len(by_name) != len(files):
        raise MacroPITRunnerError("materialized file universe differs")
    root_info = os.lstat(SOURCE_ROOT)
    if not stat.S_ISDIR(root_info.st_mode) or stat.S_IMODE(root_info.st_mode) != 0o700 or SOURCE_ROOT.is_symlink():
        raise MacroPITRunnerError("materialized root type or mode differs")
    if {item.name for item in os.scandir(SOURCE_ROOT)} != set(expected) | {MATERIALIZATION_MANIFEST.name}:
        raise MacroPITRunnerError("materialized tree has missing or extra files")
    for name, binding in expected.items():
        item = by_name[name]
        path = SOURCE_ROOT / name
        info = os.lstat(path)
        expected_sha = binding.body_sha256 if name == binding.logical_name else binding.sidecar_sha256
        if (
            set(item) != {"kind", "logical_name", "sha256", "bytes"}
            or item["sha256"] != expected_sha
            or item["bytes"] != info.st_size
            or not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or path.is_symlink()
        ):
            raise MacroPITRunnerError("materialized file metadata differs")
    additions = (
        (str(MATERIALIZATION_MANIFEST.relative_to(ROOT)), manifest_sha),
        (str(MATERIALIZATION_RECEIPT.relative_to(ROOT)), core.sha256_bytes(receipt_raw)),
        (str(MATERIALIZATION_REVIEW.relative_to(ROOT)), core.sha256_bytes(review_raw)),
    )
    inputs = tuple(sorted((*plan.input_hashes, *additions), key=lambda item: item[0].encode("utf-8")))
    return core.LineagePlan(plan.bundle_sha256, plan.bindings, inputs)


def fresh_run() -> None:
    """Execute a fresh run only after the future exact-hash review gate is clean."""

    _verify_governance()
    implementation_sha256, tests_sha256, files = implementation_binding()
    review_sha256 = _require_implementation_review(files)
    if any(path.exists() for path in (LOCK_PATH, TEMP_DIRECTORY, FINAL_DIRECTORY, PUBLIC_RECEIPT)):
        raise MacroPITRunnerError("fresh-run output precondition differs")
    try:
        bundle_bytes = PRIVATE_BUNDLE.read_bytes()
    except OSError as exc:
        raise MacroPITRunnerError("fixed private provenance bundle is unavailable") from exc
    plan = _preflight_materialized_tree(core.load_bound_lineage_plan(bundle_bytes))
    run_identity = core.canonical_run_identity(implementation_sha256=implementation_sha256, tests_sha256=tests_sha256, inputs=plan.input_hashes)
    ACCOUNT_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ACCOUNT_ROOT, 0o700)
    started = _state(run_identity, "started", plan.input_hashes)
    started_raw = core.canonical_bytes(started)
    _write_exclusive(LOCK_PATH, started_raw)
    _fsync_directory(LOCK_PATH.parent)
    try:
        TEMP_DIRECTORY.mkdir(mode=0o700)
        states, observations = core.consume_lineage(plan, _source_loader)
        panel_rows = core.evaluate_panel(states, observations)
        panel = {
            "schema_version": "1.0", "artifact": "macro_pit_feature_admission_v1_private_panel",
            "run_identity": run_identity, "series_admission_states": states,
            "rows": panel_rows, "authority_closure": core.AUTHORITY_CLOSURE,
        }
        panel_raw = core.canonical_bytes(panel)
        panel_sha = core.sha256_bytes(panel_raw)
        lineage = {
            "contract_sha256": core.CONTRACT_CHAIN[-1][1],
            "implementation_sha256": implementation_sha256,
            "tests_sha256": tests_sha256,
            "runtime_identity": _runtime_identity(),
            "all_input_file_sha256s": [{"path": path, "sha256": sha} for path, sha in plan.input_hashes],
            "private_panel_sha256": panel_sha,
            "row_count": len(panel_rows),
        }
        lineage_raw = core.canonical_bytes(lineage)
        lineage_sha = core.sha256_bytes(lineage_raw)
        _write_exclusive(TEMP_DIRECTORY / "feature-panel.json", panel_raw)
        _write_exclusive(TEMP_DIRECTORY / "lineage.json", lineage_raw)
        _fsync_directory(TEMP_DIRECTORY)
        os.replace(TEMP_DIRECTORY, FINAL_DIRECTORY)
        _fsync_directory(FINAL_DIRECTORY.parent)
        private_complete = _state(run_identity, "private_complete", plan.input_hashes, private_panel_sha256=panel_sha, private_lineage_sha256=lineage_sha)
        private_raw = _cas_state(started_raw, private_complete)
        summary = core.public_ledger_summary(panel_rows, states)
        receipt = _receipt(status="completed", run_identity=run_identity, implementation_sha256=implementation_sha256, tests_sha256=tests_sha256, implementation_review_sha256=review_sha256, panel_sha256=panel_sha, lineage_sha256=lineage_sha, summary=summary)
        receipt_raw = core.canonical_bytes(receipt)
        completed = _state(run_identity, "public_complete", plan.input_hashes, private_panel_sha256=panel_sha, private_lineage_sha256=lineage_sha, public_receipt_sha256=core.sha256_bytes(receipt_raw))
        _publish_receipt_and_complete(receipt_raw, private_raw, completed)
    except BaseException:
        failed = _state(run_identity, "failed", plan.input_hashes)
        try:
            if TEMP_DIRECTORY.is_dir() and not (TEMP_DIRECTORY / "failure-diagnostic.json").exists():
                diagnostic = {
                    "schema_version": "1.0",
                    "artifact": "macro_pit_feature_admission_v1_private_failure_diagnostic",
                    "run_identity": run_identity,
                    "status": "failed_without_partial_admission",
                    "authority_closure": core.AUTHORITY_CLOSURE,
                }
                _write_exclusive(TEMP_DIRECTORY / "failure-diagnostic.json", core.canonical_bytes(diagnostic))
                _fsync_directory(TEMP_DIRECTORY)
            current = LOCK_PATH.read_bytes()
            current_state = json.loads(current).get("state")
            if current_state == "started" and not FINAL_DIRECTORY.exists():
                _cas_state(current, failed)
            if current_state == "started" and not FINAL_DIRECTORY.exists() and not PUBLIC_RECEIPT.exists():
                failure = _receipt(status="failed", run_identity=run_identity, implementation_sha256=implementation_sha256, tests_sha256=tests_sha256, implementation_review_sha256=review_sha256)
                _write_exclusive(PUBLIC_RECEIPT, core.canonical_bytes(failure))
                _fsync_directory(PUBLIC_RECEIPT.parent)
        finally:
            raise


def publication_recovery() -> None:
    """Publish from the fixed final private directory without reading sources."""

    _verify_governance()
    implementation_sha256, tests_sha256, files = implementation_binding()
    review_sha256 = _require_implementation_review(files)
    if TEMP_DIRECTORY.exists() or not LOCK_PATH.exists() or not FINAL_DIRECTORY.is_dir():
        raise MacroPITRunnerError("publication-recovery precondition differs")
    lock_raw = LOCK_PATH.read_bytes()
    try:
        lock = json.loads(lock_raw)
        inputs = tuple((item["path"], item["sha256"]) for item in lock["inputs"])
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise MacroPITRunnerError("publication-recovery state differs") from exc
    expected_identity = core.canonical_run_identity(implementation_sha256=implementation_sha256, tests_sha256=tests_sha256, inputs=inputs)
    if lock.get("run_identity") != expected_identity or lock.get("state") not in {"started", "private_complete"}:
        raise MacroPITRunnerError("publication-recovery identity or state differs")
    panel_raw = (FINAL_DIRECTORY / "feature-panel.json").read_bytes()
    lineage_raw = (FINAL_DIRECTORY / "lineage.json").read_bytes()
    panel = json.loads(panel_raw)
    lineage = json.loads(lineage_raw)
    if panel_raw != core.canonical_bytes(panel) or lineage_raw != core.canonical_bytes(lineage):
        raise MacroPITRunnerError("final private serialization differs")
    panel_sha = core.sha256_bytes(panel_raw)
    lineage_sha = core.sha256_bytes(lineage_raw)
    if (
        panel.get("run_identity") != expected_identity
        or lineage.get("private_panel_sha256") != panel_sha
        or lineage.get("implementation_sha256") != implementation_sha256
        or lineage.get("tests_sha256") != tests_sha256
        or lineage.get("all_input_file_sha256s") != lock["inputs"]
        or lineage.get("row_count") != len(panel.get("rows", []))
    ):
        raise MacroPITRunnerError("final private binding differs")
    if lock["state"] == "private_complete" and (
        lock.get("private_panel_sha256") != panel_sha
        or lock.get("private_lineage_sha256") != lineage_sha
    ):
        raise MacroPITRunnerError("private-complete lock hashes differ")
    states = panel.get("series_admission_states")
    if not isinstance(states, dict):
        raise MacroPITRunnerError("final private series states differ")
    summary = core.public_ledger_summary(panel["rows"], states)
    if lock["state"] == "started":
        lock = _state(expected_identity, "private_complete", inputs, private_panel_sha256=panel_sha, private_lineage_sha256=lineage_sha)
        lock_raw = _cas_state(lock_raw, lock)
    receipt = _receipt(status="completed", run_identity=expected_identity, implementation_sha256=implementation_sha256, tests_sha256=tests_sha256, implementation_review_sha256=review_sha256, panel_sha256=panel_sha, lineage_sha256=lineage_sha, summary=summary)
    receipt_raw = core.canonical_bytes(receipt)
    completed = _state(expected_identity, "public_complete", inputs, private_panel_sha256=panel_sha, private_lineage_sha256=lineage_sha, public_receipt_sha256=core.sha256_bytes(receipt_raw))
    if PUBLIC_RECEIPT.exists():
        _complete_existing_receipt(receipt_raw, lock_raw, completed)
    else:
        _publish_receipt_and_complete(receipt_raw, lock_raw, completed)


def _complete_existing_receipt(
    expected_receipt_raw: bytes,
    prior_lock_raw: bytes,
    completed_state: Mapping[str, Any],
) -> None:
    if PUBLIC_RECEIPT.read_bytes() != expected_receipt_raw:
        raise MacroPITRunnerError("existing public receipt differs")
    _cas_state(prior_lock_raw, completed_state)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("fresh", "recover"))
    args = parser.parse_args()
    fresh_run() if args.mode == "fresh" else publication_recovery()


if __name__ == "__main__":
    main()
