"""Publish the fixed Program 4 v2 forward-signal declaration."""

from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.program4_lead_analyst_forward_v2 import (  # noqa: E402
    canonical_bytes, declaration, sha256_bytes,
)


ROOT = pathlib.Path(__file__).resolve().parents[3]
PREREG = ROOT / "docs/fund/program4-lead-analyst-forward-prereg-v2-2026-08-19.md"
OUTPUT = ROOT / "docs/fund/program4-lead-analyst-forward-declaration-v2-2026-08-19.json"


def main() -> int:
    payload = declaration(sha256_bytes(PREREG.read_bytes()))
    body = canonical_bytes(payload)
    descriptor = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
    print(json.dumps({"output": str(OUTPUT), "sha256": sha256_bytes(body)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
