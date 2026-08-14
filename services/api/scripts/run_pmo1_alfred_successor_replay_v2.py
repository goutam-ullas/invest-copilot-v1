"""Execute one bounded duplicate-pass PMO1 ALFRED offline replay."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot  # noqa: E402
from app.fund_policy import pmo1_alfred_successor_replay_v2 as replay  # noqa: E402
from scripts.run_pmo1_alfred_snapshot_v1 import write_once  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
OWNER_ROOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
STAGING_ROOT = OWNER_ROOT / "alfred-successor-v4/staging"
SNAPSHOT_PATH = OWNER_ROOT / "pmo1-alfred-successor-output1-snapshot-v1.json"
TERMINAL_REVIEW_PATH = ROOT / "docs/fund/PMO1-ALFRED-successor-output1-snapshot-v1-terminal-independent-review-2026-08-11.json"
CONTRACT_PATH = ROOT / "docs/fund/PMO1-ALFRED-successor-replay-v2-execution-contract-2026-08-11.json"
CONTRACT_SHA256 = "901960fb6702db2e22fc26d35353030c623db58bde254634cf77948e2036951e"
IMPLEMENTATION_REVIEW_PATH = ROOT / "docs/fund/PMO1-ALFRED-successor-replay-v2-implementation-independent-review-2026-08-11.json"
PRIVATE_FINAL = OWNER_ROOT / "pmo1-alfred-successor-replay-v2"
PRIVATE_TEMP = OWNER_ROOT / ".pmo1-alfred-successor-replay-v2.tmp"
PUBLIC_RECEIPT = ROOT / "docs/fund/PMO1-ALFRED-successor-replay-v2-public-receipt-2026-08-11.json"
PUBLIC_CANDIDATE_NAME = ".public-receipt.json"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def implementation_files() -> dict[str, str]:
    names = (
        "services/api/app/fund_policy/pmo1_alfred_successor_replay_v2.py",
        "services/api/scripts/run_pmo1_alfred_successor_replay_v2.py",
        "services/api/tests/test_pmo1_alfred_successor_replay_v2.py",
        "services/api/tests/test_run_pmo1_alfred_successor_replay_v2.py",
        "services/api/app/fund_policy/pmo1_alfred_snapshot_v1.py",
        "services/api/app/fund_policy/alfred_successor_acquisition_v4.py",
        "services/api/app/fund_policy/alfred_successor_reconstruction_v4.py",
        "services/api/app/fund_policy/raw_source_archive.py",
        "services/api/scripts/run_pmo1_alfred_snapshot_v1.py",
    )
    return {name: file_sha256(ROOT / name) for name in names}


def require_review(files: dict[str, str]) -> str:
    if file_sha256(CONTRACT_PATH) != CONTRACT_SHA256:
        raise RuntimeError("replay execution contract hash differs")
    raw = IMPLEMENTATION_REVIEW_PATH.read_bytes()
    review = json.loads(raw)
    if (
        review.get("governing_contract_sha256") != CONTRACT_SHA256
        or review.get("reviewed_files") != files
        or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        or review.get("verdict") != "pass_one_exact_bounded_offline_replay"
    ):
        raise RuntimeError("replay implementation review differs")
    return hashlib.sha256(raw).hexdigest()


def build_receipt(
    results: list[dict[str, object]], private_manifest_sha256: str,
    files: dict[str, str], implementation_review_sha256: str,
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "artifact": "PMO1_ALFRED_successor_replay_v2_public_receipt",
        "status": "completed_pending_independent_terminal_review",
        "snapshot_sha256": replay.SNAPSHOT_SHA256,
        "snapshot_terminal_review_sha256": replay.SNAPSHOT_TERMINAL_REVIEW_SHA256,
        "execution_contract_sha256": CONTRACT_SHA256,
        "implementation_files": files,
        "implementation_review_sha256": implementation_review_sha256,
        "private_manifest_sha256": private_manifest_sha256,
        "series": results,
        "duplicate_passes_match": all(item["duplicate_pass_match"] is True for item in results),
        "authority": {
            "network_or_provider_calls": False, "portfolio_outcomes": False,
            "feature_construction": False, "calibration": False, "selection": False,
            "module_admission": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def validate_completed_temp(files: dict[str, str], implementation_review_sha256: str) -> None:
    manifest_path = PRIVATE_TEMP / "materialization-manifest.json"
    receipt_path = PRIVATE_TEMP / PUBLIC_CANDIDATE_NAME
    manifest_raw = manifest_path.read_bytes()
    receipt_raw = receipt_path.read_bytes()
    manifest = json.loads(manifest_raw)
    receipt = json.loads(receipt_raw)
    if manifest_raw != snapshot.canonical_bytes(manifest) or receipt_raw != snapshot.canonical_bytes(receipt):
        raise RuntimeError("replay completed temp is noncanonical")
    private_hash = hashlib.sha256(manifest_raw).hexdigest()
    rows = manifest.get("series")
    result_keys = {
        "series_id", "interval_row_count", "interval_stream_sha256",
        "vintage_date_count", "observation_start", "observation_end",
        "duplicate_pass_match", "materialization_bytes", "materialization_sha256",
    }
    if (
        not isinstance(rows, list)
        or [item.get("series_id") for item in rows if isinstance(item, dict)] != list(snapshot.SERIES)
        or any(not isinstance(item, dict) or set(item) != result_keys for item in rows)
        or any(
            type(item["interval_row_count"]) is not int
            or not 0 <= item["interval_row_count"] <= replay.MAX_INTERVAL_ROWS
            or type(item["vintage_date_count"]) is not int
            or not 1 <= item["vintage_date_count"] <= 10_000
            or type(item["materialization_bytes"]) is not int
            or not 0 <= item["materialization_bytes"] <= replay.MAX_MATERIALIZATION_BYTES
            or item["duplicate_pass_match"] is not True
            or not all(isinstance(item[key], str) for key in (
                "series_id", "interval_stream_sha256", "observation_start",
                "observation_end", "materialization_sha256",
            ))
            for item in rows
        )
        or any(
            re.fullmatch(r"[0-9a-f]{64}", item[key]) is None
            for item in rows
            for key in ("interval_stream_sha256", "materialization_sha256")
        )
    ):
        raise RuntimeError("replay completed temp result schema differs")
    try:
        if any(
            date.fromisoformat(item["observation_start"])
            > date.fromisoformat(item["observation_end"])
            for item in rows
        ):
            raise ValueError("reversed result dates")
    except ValueError as exc:
        raise RuntimeError("replay completed temp result date differs") from exc
    expected_manifest = {
        "schema_version": "1.0",
        "artifact": "PMO1_ALFRED_successor_replay_v2_private_manifest",
        "snapshot_sha256": replay.SNAPSHOT_SHA256,
        "snapshot_terminal_review_sha256": replay.SNAPSHOT_TERMINAL_REVIEW_SHA256,
        "execution_contract_sha256": CONTRACT_SHA256,
        "implementation_files": files,
        "implementation_review_sha256": implementation_review_sha256,
        "series": rows,
    }
    if manifest != expected_manifest:
        raise RuntimeError("replay completed private manifest differs")
    expected_receipt = build_receipt(
        rows, private_hash, files,
        implementation_review_sha256,
    )
    if (
        manifest.get("execution_contract_sha256") != CONTRACT_SHA256
        or manifest.get("implementation_files") != files
        or manifest.get("implementation_review_sha256") != implementation_review_sha256
        or receipt.get("private_manifest_sha256") != private_hash
        or receipt.get("execution_contract_sha256") != CONTRACT_SHA256
        or receipt.get("implementation_files") != files
        or receipt.get("implementation_review_sha256") != implementation_review_sha256
        or receipt != expected_receipt
    ):
        raise RuntimeError("replay completed temp binding differs")
    expected = {PUBLIC_CANDIDATE_NAME, "materialization-manifest.json"}
    for item in rows:
        path = PRIVATE_TEMP / f"{item['series_id']}.jsonl"
        expected.add(path.name)
        if (
            not path.is_file() or path.is_symlink()
            or path.stat().st_mode & 0o777 != 0o600
            or path.stat().st_size != item.get("materialization_bytes")
            or file_sha256(path) != item.get("materialization_sha256")
            or item.get("materialization_sha256") != item.get("interval_stream_sha256")
            or item.get("duplicate_pass_match") is not True
        ):
            raise RuntimeError("replay completed materialization differs")
    if {path.name for path in PRIVATE_TEMP.iterdir()} != expected:
        raise RuntimeError("replay completed temp file universe differs")
    if any(
        path.stat().st_mode & 0o777 != 0o600
        for path in (manifest_path, receipt_path)
    ):
        raise RuntimeError("replay completed metadata permissions differ")


def publish_completed_temp(files: dict[str, str], implementation_review_sha256: str) -> None:
    validate_completed_temp(files, implementation_review_sha256)
    candidate = PRIVATE_TEMP / PUBLIC_CANDIDATE_NAME
    manifest = PRIVATE_TEMP / "materialization-manifest.json"
    if not candidate.is_file() or not manifest.is_file():
        raise RuntimeError("replay temp is not publication-complete")
    PRIVATE_FINAL.mkdir(mode=0o700, exist_ok=True)
    if PRIVATE_FINAL.stat().st_mode & 0o777 != 0o700:
        raise RuntimeError("replay final directory is not private")
    _fsync_directory(OWNER_ROOT)
    private_names = sorted(
        path.name for path in PRIVATE_TEMP.iterdir()
        if path.name != PUBLIC_CANDIDATE_NAME
    )
    expected_names = sorted([*snapshot.SERIES, "materialization-manifest" + ".json"])
    expected_names = sorted([name + ".jsonl" if name in snapshot.SERIES else name for name in expected_names])
    if private_names != expected_names:
        raise RuntimeError("replay publication file universe differs")
    for name in private_names:
        source = PRIVATE_TEMP / name
        target = PRIVATE_FINAL / name
        try:
            os.link(source, target)
        except FileExistsError:
            if file_sha256(source) != file_sha256(target):
                raise RuntimeError("replay resumed private target differs")
    _fsync_directory(PRIVATE_FINAL)
    try:
        os.link(candidate, PUBLIC_RECEIPT)
    except FileExistsError:
        if file_sha256(candidate) != file_sha256(PUBLIC_RECEIPT):
            raise RuntimeError("replay resumed public receipt differs")
    _fsync_directory(PUBLIC_RECEIPT.parent)
    shutil.rmtree(PRIVATE_TEMP)
    _fsync_directory(OWNER_ROOT)


def main() -> None:
    files = implementation_files()
    implementation_review_sha256 = require_review(files)
    if PRIVATE_TEMP.exists() and (PRIVATE_TEMP / PUBLIC_CANDIDATE_NAME).is_file():
        publish_completed_temp(files, implementation_review_sha256)
        print(json.dumps({"status": "resumed_completed_publication"}, sort_keys=True))
        return
    if PRIVATE_FINAL.exists() or PUBLIC_RECEIPT.exists():
        raise SystemExit("refusing to overwrite PMO1 successor replay evidence")
    if PRIVATE_TEMP.exists():
        shutil.rmtree(PRIVATE_TEMP)
    PRIVATE_TEMP.mkdir(mode=0o700)
    publication_ready = False
    try:
        index = replay.SnapshotIndex.production(
            STAGING_ROOT, SNAPSHOT_PATH, TERMINAL_REVIEW_PATH
        )
        results = []
        for series_id in snapshot.SERIES:
            result = replay.replay_duplicate_pair(
                index, series_id, PRIVATE_TEMP, PRIVATE_TEMP / f"{series_id}.jsonl"
            )
            results.append(result)
        private_manifest = {
            "schema_version": "1.0",
            "artifact": "PMO1_ALFRED_successor_replay_v2_private_manifest",
            "snapshot_sha256": replay.SNAPSHOT_SHA256,
            "snapshot_terminal_review_sha256": replay.SNAPSHOT_TERMINAL_REVIEW_SHA256,
            "execution_contract_sha256": CONTRACT_SHA256,
            "implementation_files": files,
            "implementation_review_sha256": implementation_review_sha256,
            "series": results,
        }
        private_bytes = snapshot.canonical_bytes(private_manifest)
        write_once(PRIVATE_TEMP / "materialization-manifest.json", private_bytes)
        private_hash = hashlib.sha256(private_bytes).hexdigest()
        receipt = build_receipt(
            results, private_hash, files, implementation_review_sha256
        )
        receipt_bytes = snapshot.canonical_bytes(receipt)
        write_once(PRIVATE_TEMP / PUBLIC_CANDIDATE_NAME, receipt_bytes)
        publication_ready = True
        publish_completed_temp(files, implementation_review_sha256)
        print(json.dumps({
            "private_manifest_sha256": private_hash,
            "public_receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
            "series_count": len(results),
        }, sort_keys=True))
    except BaseException:
        if PRIVATE_TEMP.exists() and not publication_ready:
            shutil.rmtree(PRIVATE_TEMP)
        raise


if __name__ == "__main__":
    main()
