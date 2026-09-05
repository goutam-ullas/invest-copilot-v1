#!/usr/bin/env python3
"""Run the sole warm-up-corrected MF-Direct D0 successor."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "services/api/scripts"
sys.path.insert(0, str(SCRIPTS))

import run_mf_direct_d0_v1 as v1


PUBLIC = ROOT / "docs/fund/mf-direct-d0-result-v2-2026-08-22.json"
V1 = ROOT / "docs/fund/mf-direct-d0-result-v1-2026-08-22.json"
REMEDIATION = ROOT / "docs/fund/mf-direct-d0-v1-warmup-remediation-2026-08-22.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    raise SystemExit(v1.main(
        public=PUBLIC,
        artifact="mf_direct_d0_result_v2",
        lineage={
            "v1_sha256": digest(V1),
            "v1_interpretation_valid": False,
            "remediation_sha256": digest(REMEDIATION),
            "change": "exclude zero-volatility and zero-gross warm-up dates only",
        },
    ))
