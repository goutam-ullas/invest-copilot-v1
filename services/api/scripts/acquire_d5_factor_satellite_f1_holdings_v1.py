"""Acquire and compare three exact official current-holdings sources."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from typing import Callable
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_factor_satellite_f1_holdings import (  # noqa: E402
    MAX_SOURCE_BYTES,
    SOURCE_REGISTRY,
    build_public_receipt,
    parse_source,
)


def _atomic_write(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
        raise


def _fetch(url: str) -> tuple[bytes, str]:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 fund-research-holdings/1.0"})
    with urlopen(request, timeout=45) as response:
        _validate_final_url(url, response.geturl())
        return response.read(MAX_SOURCE_BYTES + 1), response.headers.get_content_type()


def _validate_final_url(requested: str, final: str) -> None:
    left = urlsplit(requested)
    right = urlsplit(final)
    if (
        left.scheme != "https"
        or right.scheme != "https"
        or right.hostname != left.hostname
        or right.path != left.path
        or right.query != left.query
        or right.username is not None
        or right.password is not None
    ):
        raise ValueError("holdings redirect escaped the exact HTTPS source")


def _validate_private_root(root: Path) -> None:
    if root.is_symlink() or not root.is_dir() or stat.S_IMODE(root.stat().st_mode) != 0o700:
        raise ValueError("private holdings root is not a real mode-0700 directory")


def receipt_from_private(private_root: Path) -> dict:
    _validate_private_root(private_root)
    expected_files = {source["filename"] for source in SOURCE_REGISTRY} | {"private-manifest.json"}
    actual_files = {path.name for path in private_root.iterdir()}
    if actual_files != expected_files or any(path.is_symlink() or not path.is_file() for path in private_root.iterdir()):
        raise ValueError("private holdings package file set differs")
    manifest_path = private_root / "private-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file() or stat.S_IMODE(manifest_path.stat().st_mode) != 0o600:
        raise ValueError("private holdings manifest is absent, symlinked, or permissive")
    private_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        private_manifest.get("schema_version") != "1.0"
        or private_manifest.get("artifact") != "d5_factor_satellite_f1_private_holdings_manifest"
        or private_manifest.get("program_id") != "d5_factor_satellite_dose:f1:holdings:v1"
    ):
        raise ValueError("private holdings manifest identity differs")
    binding = private_manifest.get("private_manifest_sha256")
    preimage = dict(private_manifest)
    preimage.pop("private_manifest_sha256", None)
    actual_binding = hashlib.sha256(
        json.dumps(preimage, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if binding != actual_binding:
        raise ValueError("private holdings manifest self-binding differs")
    reparsed: dict[str, dict] = {}
    for source in SOURCE_REGISTRY:
        path = private_root / source["filename"]
        if stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise ValueError("private holdings source mode is not 0600")
        expected_snapshot = private_manifest["sources"].get(source["source_id"])
        if not isinstance(expected_snapshot, dict):
            raise ValueError("private holdings snapshot identity differs")
        reparsed[source["source_id"]] = parse_source(source, path.read_bytes(), {
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "html": "text/html",
            "json": "application/json",
        }[source["format"]])
        if reparsed[source["source_id"]] != expected_snapshot:
            raise ValueError("private holdings source does not match its authenticated snapshot")
    receipt = build_public_receipt(reparsed)
    if private_manifest.get("public_receipt_content_sha256") != receipt["content_sha256"]:
        raise ValueError("private holdings manifest receipt binding differs")
    return receipt


def acquire_holdings(
    private_root: Path,
    *,
    fetcher: Callable[[str], tuple[bytes, str]] = _fetch,
) -> tuple[dict[str, dict], dict]:
    private_root = private_root.resolve(strict=False)
    if private_root.exists() or private_root.is_symlink():
        raise FileExistsError("private holdings package destination already exists")
    private_root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = Path(tempfile.mkdtemp(prefix=f".{private_root.name}.", dir=private_root.parent))
    os.chmod(staging, 0o700)
    try:
        snapshots: dict[str, dict] = {}
        for source in SOURCE_REGISTRY:
            body, content_type = fetcher(source["url"])
            snapshots[source["source_id"]] = parse_source(source, body, content_type)
            _atomic_write(staging / source["filename"], body)
        receipt = build_public_receipt(snapshots)
        private_manifest = {
            "schema_version": "1.0",
            "artifact": "d5_factor_satellite_f1_private_holdings_manifest",
            "program_id": "d5_factor_satellite_dose:f1:holdings:v1",
            "sources": snapshots,
            "public_receipt_content_sha256": receipt["content_sha256"],
        }
        private_manifest["private_manifest_sha256"] = hashlib.sha256(
            json.dumps(private_manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        _atomic_write(
            staging / "private-manifest.json",
            (json.dumps(private_manifest, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8"),
        )
        os.rename(staging, private_root)
        return snapshots, receipt
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-root", type=Path, required=True)
    parser.add_argument("--public-receipt", type=Path, required=True)
    parser.add_argument("--receipt-only", action="store_true")
    args = parser.parse_args()
    if args.receipt_only:
        receipt = receipt_from_private(args.private_root.resolve())
    else:
        _, receipt = acquire_holdings(args.private_root.resolve())
    _atomic_write(
        args.public_receipt.resolve(),
        (json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("ascii"),
        mode=0o644,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
