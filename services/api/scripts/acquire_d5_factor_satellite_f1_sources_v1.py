"""Acquire four exact public regulatory PDFs into private research evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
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

from app.fund_policy.d5_factor_satellite_f1_sources import (  # noqa: E402
    MAX_DOCUMENT_BYTES,
    SOURCE_REGISTRY,
    build_public_receipt,
    validate_pdf_response,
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
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 fund-research-source-binding/1.0"})
    with urlopen(request, timeout=30) as response:
        _validate_final_url(url, response.geturl())
        body = response.read(MAX_DOCUMENT_BYTES + 1)
        return body, response.headers.get_content_type()


def _validate_final_url(requested: str, final: str) -> None:
    requested_parts = urlsplit(requested)
    final_parts = urlsplit(final)
    if (
        requested_parts.scheme != "https"
        or final_parts.scheme != "https"
        or final_parts.hostname != requested_parts.hostname
        or final_parts.path != requested_parts.path
        or final_parts.query != requested_parts.query
        or final_parts.username is not None
        or final_parts.password is not None
    ):
        raise ValueError("official source redirect escaped the exact HTTPS source")


def _validate_private_root(root: Path) -> None:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("private package root is not a real directory")
    if stat.S_IMODE(root.stat().st_mode) != 0o700:
        raise ValueError("private package root mode is not 0700")


def receipt_from_private(private_root: Path) -> dict:
    _validate_private_root(private_root)
    expected_files = {source["filename"] for source in SOURCE_REGISTRY} | {"private-manifest.json"}
    actual_files = {path.name for path in private_root.iterdir()}
    if actual_files != expected_files or any(path.is_symlink() or not path.is_file() for path in private_root.iterdir()):
        raise ValueError("private source package file set differs")
    manifest_path = private_root / "private-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("private manifest is absent or symlinked")
    if stat.S_IMODE(manifest_path.stat().st_mode) != 0o600:
        raise ValueError("private manifest mode is not 0600")
    manifest = json.loads(manifest_path.read_text(encoding="ascii"))
    receipt = build_public_receipt(manifest)
    for source, expected_entry in zip(SOURCE_REGISTRY, manifest["entries"], strict=True):
        path = private_root / source["filename"]
        if stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise ValueError("private source file mode is not 0600")
        body = path.read_bytes()
        actual_entry = validate_pdf_response(source, body, expected_entry["content_type"])
        if actual_entry != expected_entry:
            raise ValueError("private source file does not match its authenticated entry")
    return receipt


def acquire_sources(
    private_root: Path,
    *,
    fetcher: Callable[[str], tuple[bytes, str]] = _fetch,
    retrieved_at_utc: str | None = None,
) -> tuple[dict, dict]:
    private_root = private_root.resolve(strict=False)
    if private_root.exists() or private_root.is_symlink():
        raise FileExistsError("private package destination already exists")
    private_root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = Path(tempfile.mkdtemp(prefix=f".{private_root.name}.", dir=private_root.parent))
    os.chmod(staging, 0o700)
    try:
        entries = []
        for source in SOURCE_REGISTRY:
            body, content_type = fetcher(source["url"])
            entry = validate_pdf_response(source, body, content_type)
            _atomic_write(staging / source["filename"], body)
            entries.append(entry)
        manifest = {
            "schema_version": "1.0",
            "artifact": "d5_factor_satellite_f1_private_official_source_manifest",
            "program_id": "d5_factor_satellite_dose:f1:sources:v1",
            "retrieved_at_utc": retrieved_at_utc or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "entries": entries,
            "consumer_boundary": "REGULATORY_METADATA_ONLY_NO_PERFORMANCE_EXTRACTION",
        }
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
        manifest["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
        receipt = build_public_receipt(manifest)
        _atomic_write(
            staging / "private-manifest.json",
            (json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("ascii"),
        )
        os.rename(staging, private_root)
        return manifest, receipt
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
        _, receipt = acquire_sources(args.private_root.resolve())
    _atomic_write(
        args.public_receipt.resolve(),
        (json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("ascii"),
        mode=0o644,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
