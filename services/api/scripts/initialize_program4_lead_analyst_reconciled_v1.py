"""Publish the reconciled Lead Analyst forward-ledger declaration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.program4_lead_analyst_forward_v2 import canonical_bytes, sha256_bytes  # noqa: E402
from app.fund_policy.program4_lead_analyst_reconciled import declaration  # noqa: E402

PREREG = ROOT / "docs/fund/program4-lead-analyst-reconciled-prereg-v1-2026-08-19.md"
OUTPUT = ROOT / "docs/fund/program4-lead-analyst-reconciled-declaration-v1-2026-08-19.json"


def main() -> int:
    body = canonical_bytes(declaration(sha256_bytes(PREREG.read_bytes())))
    descriptor = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
    print(json.dumps({"output": str(OUTPUT), "sha256": sha256_bytes(body)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
