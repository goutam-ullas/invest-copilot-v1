#!/usr/bin/env python3
"""Execute the corrected V20 QV confidence-closure measurements."""

from __future__ import annotations

import runpy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
V1 = ROOT / "services/api/scripts/run_v20_qv_confidence_v1.py"


if __name__ == "__main__":
    namespace = runpy.run_path(str(V1), run_name="v20_qv_confidence_v2")
    output = ROOT / "docs/fund/v20-qv-confidence-result-v2-2026-08-19.json"
    raise SystemExit(namespace["main"](output))
