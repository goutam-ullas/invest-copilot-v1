#!/usr/bin/env python3
"""Publish the deterministic value-blind F8.1 source manifest."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
API_ROOT = ROOT / "services" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.fund_policy.forward_source_manifest_v1 import (  # noqa: E402
    build_source_manifest,
    validate_source_manifest,
)


OUTPUT = ROOT / "docs/fund/f8-current-starting-conditions-source-manifest-v1-2026-08-20.json"


def main() -> None:
    manifest = build_source_manifest()
    validate_source_manifest(manifest)
    encoded = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    OUTPUT.write_bytes(encoded)
    print(json.dumps({
        "path": str(OUTPUT.relative_to(ROOT)),
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "status": manifest["status"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
