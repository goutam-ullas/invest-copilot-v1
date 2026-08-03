"""Initialize or seal the ignored private Stage 1 evidence bundle.

This utility never connects to IBKR. Exported files are placed manually in the
created directory, then `--seal` records their SHA-256 digests in the manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import stat
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.account_evidence import (
    EVIDENCE_SCHEMA_VERSION,
    MAX_EVIDENCE_FILE_BYTES,
    MAX_MANIFEST_BYTES,
    REQUIRED_SECTIONS,
    _read_bounded_regular_file,
    _safe_relative_parts,
)
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile

DEFAULT_PRIVATE_EVIDENCE_BASE = (
    pathlib.Path(__file__).resolve().parents[1] / ".fund-account-truth"
)
REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[3]


def _write_manifest(
    path: pathlib.Path, payload: dict, *, exclusive: bool = False, directory_fd: int | None = None
) -> None:
    rendered = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    if len(rendered) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds size limit")
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    flags |= os.O_EXCL if exclusive else os.O_TRUNC
    target = path.name if directory_fd is not None else path
    descriptor = os.open(target, flags, 0o600, dir_fd=directory_fd)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("manifest must be a regular file")
        written = 0
        while written < len(rendered):
            written += os.write(descriptor, rendered[written:])
        os.fsync(descriptor)
        os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def _open_private_directory(root: pathlib.Path) -> int:
    root = root.expanduser().absolute()
    if ".fund-account-truth" not in root.parts:
        raise ValueError("evidence root must be inside a .fund-account-truth directory")
    if root.is_relative_to(REPOSITORY_ROOT) and not root.is_relative_to(
        DEFAULT_PRIVATE_EVIDENCE_BASE
    ):
        raise ValueError("in-repository evidence roots must use the canonical gitignored directory")

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(root.anchor, flags)
    try:
        for index, part in enumerate(root.parts[1:]):
            try:
                child = os.open(part, flags, dir_fd=descriptor)
            except FileNotFoundError:
                os.mkdir(part, mode=0o700, dir_fd=descriptor)
                child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if part == ".fund-account-truth" or index == len(root.parts[1:]) - 1:
                os.fchmod(descriptor, 0o700)
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def initialize_bundle(root: pathlib.Path, owner_config: pathlib.Path) -> pathlib.Path:
    profile = load_owner_profile(owner_config)
    root = root.expanduser().absolute()
    directory_fd = _open_private_directory(root)
    try:
        manifest_path = root / "manifest.json"
        payload = {
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "owner_profile_id": profile.profile_id,
            "source_provider": "IBKR Ireland",
            "account_inception_date": "REPLACE_WITH_YYYY-MM-DD",
            "coverage_start": "REPLACE_WITH_ACCOUNT_INCEPTION_DATE",
            "coverage_end": "REPLACE_WITH_STATEMENT_END_DATE",
            "complete_since_account_inception": False,
            "expected_account_count": "REPLACE_WITH_AUTHENTICATED_ACCOUNT_COUNT",
            "account_scope_evidence": {
                "provider_path": "snaptrade_account_scope.json",
                "provider_sha256": "",
                "owner_confirmation_path": "owner_account_scope_confirmation.json",
                "owner_confirmation_sha256": "",
            },
            "files": [
                {"section": section, "path": f"{section}.csv", "sha256": ""}
                for section in sorted(REQUIRED_SECTIONS)
            ],
        }
        _write_manifest(manifest_path, payload, exclusive=True, directory_fd=directory_fd)
        provider_scope = {
            "schema_version": "1.0",
            "source_provider": "SnapTrade",
            "canonical_brokerage_id": "interactive_brokers",
            "legal_custodian": "Interactive Brokers Ireland Limited",
            "retrieved_at": "REPLACE_WITH_TIMEZONE_AWARE_TIMESTAMP",
            "account_ids": [],
            "authorization_ids": [],
        }
        _write_manifest(
            root / "snaptrade_account_scope.json",
            provider_scope,
            exclusive=True,
            directory_fd=directory_fd,
        )
        owner_scope = {
            "schema_version": "1.0",
            "owner_profile_id": profile.profile_id,
            "accepted_by_profile_id": profile.profile_id,
            "accepted_at": "REPLACE_WITH_TIMEZONE_AWARE_TIMESTAMP",
            "canonical_brokerage_id": "interactive_brokers",
            "legal_custodian": "Interactive Brokers Ireland Limited",
            "account_ids": [],
            "provider_evidence_sha256": "REPLACE_WITH_PROVIDER_FILE_SHA256",
        }
        _write_manifest(
            root / "owner_account_scope_confirmation.json",
            owner_scope,
            exclusive=True,
            directory_fd=directory_fd,
        )
    finally:
        os.close(directory_fd)
    return manifest_path


def seal_bundle(manifest_path: pathlib.Path) -> None:
    manifest_path = manifest_path.expanduser().absolute()
    data, error = _read_bounded_regular_file(
        manifest_path.parent, manifest_path.name, MAX_MANIFEST_BYTES
    )
    if error or data is None:
        raise ValueError(f"unsafe manifest: {error}")
    try:
        payload = json.loads(data.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("manifest must be valid UTF-8 JSON") from exc
    files = payload.get("files")
    if not isinstance(files, list):
        raise ValueError("manifest files must be a list")
    seen_sections: set[str] = set()
    seen_paths: set[tuple[str, ...]] = set()
    seen_hashes: set[str] = set()
    scope = payload.get("account_scope_evidence")
    if not isinstance(scope, dict):
        raise ValueError("manifest account_scope_evidence must be an object")
    for label, path_key, hash_key in (
        ("provider", "provider_path", "provider_sha256"),
        ("owner", "owner_confirmation_path", "owner_confirmation_sha256"),
    ):
        parts = _safe_relative_parts(scope.get(path_key))
        if parts is None or parts in seen_paths:
            raise ValueError(f"unsafe or duplicate {label} account-scope evidence path")
        seen_paths.add(parts)
        data, error = _read_bounded_regular_file(
            manifest_path.parent, scope.get(path_key), MAX_MANIFEST_BYTES
        )
        if error or data is None:
            raise ValueError(f"unsafe {label} account-scope evidence file: {error}")
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen_hashes:
            raise ValueError("provider and owner account-scope evidence must be distinct")
        seen_hashes.add(digest)
        scope[hash_key] = digest
    for item in files:
        if not isinstance(item, dict) or item.get("section") not in REQUIRED_SECTIONS:
            raise ValueError("manifest contains an invalid evidence section")
        section = str(item["section"])
        if section in seen_sections:
            raise ValueError(f"duplicate evidence section: {section}")
        seen_sections.add(section)
        parts = _safe_relative_parts(item.get("path"))
        if parts is None or parts in seen_paths:
            raise ValueError(f"unsafe or duplicate evidence path for {section}")
        seen_paths.add(parts)
        data, error = _read_bounded_regular_file(
            manifest_path.parent.resolve(), item.get("path"), MAX_EVIDENCE_FILE_BYTES
        )
        if error or data is None:
            raise ValueError(f"unsafe evidence file for {section}: {error}")
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen_hashes:
            raise ValueError(f"duplicate evidence content for {section}")
        seen_hashes.add(digest)
        item["sha256"] = digest
    if seen_sections != REQUIRED_SECTIONS:
        raise ValueError("manifest does not contain the complete required section set")
    payload["sealed_at"] = datetime.now(timezone.utc).isoformat()
    _write_manifest(manifest_path, payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize or seal private fund account evidence")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        help="Private owner evidence directory; defaults to .fund-account-truth/<profile_id>",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--init", action="store_true")
    action.add_argument("--seal", action="store_true")
    args = parser.parse_args()
    try:
        profile = load_owner_profile(args.owner_config)
        root = args.root or (DEFAULT_PRIVATE_EVIDENCE_BASE / profile.profile_id)
        if args.init:
            path = initialize_bundle(root, args.owner_config)
            print(path.resolve())
        else:
            path = root / "manifest.json"
            seal_bundle(path)
            print(path.resolve())
    except Exception as exc:
        print(f"Stage 1 evidence bundle operation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
