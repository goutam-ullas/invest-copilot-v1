"""Write exactly one canonical PMO1 ALFRED output-1 snapshot manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot  # noqa: E402


def write_once(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.resolve(strict=True) != path.parent.absolute():
        raise RuntimeError("snapshot output parent contains a symlink")
    temporary = path.parent / f".{path.name}.tmp-{secrets.token_hex(8)}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if temporary.read_bytes() != payload:
            raise RuntimeError("snapshot temporary verification differs")
        os.link(temporary, path)
    finally:
        os.close(descriptor)
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staging-root", type=Path, required=True)
    parser.add_argument("--provenance-bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = snapshot.build_snapshot(args.staging_root, args.provenance_bundle)
    payload = snapshot.canonical_bytes(result)
    write_once(args.output, payload)
    print(json.dumps({
        "artifact": result["artifact"],
        "file_count": len(result["files"]),
        "manifest_sha256": hashlib.sha256(payload).hexdigest(),
        "selected_bytes": result["selected_bytes"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
