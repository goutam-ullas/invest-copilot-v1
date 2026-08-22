#!/usr/bin/env python3
"""Run the explicitly post-result faithful-compression V2 sensitivity."""

from __future__ import annotations

import runpy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
V1 = ROOT / "services/api/scripts/run_qv_direct_index_v1.py"


if __name__ == "__main__":
    namespace = runpy.run_path(str(V1), run_name="qv_direct_index_v2")
    raise SystemExit(namespace["main"](
        public=ROOT / "docs/fund/qv-direct-index-compression-result-v2-2026-08-22.json",
        private=ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/qv-direct-index-v2/private-paths-v2.json",
        constructor_module="app.fund_policy.qv_direct_index_v2",
        artifact="qv_direct_index_compression_result_v2",
        design_generation="V2_POST_RESULT_STRUCTURAL_SENSITIVITY",
        targets=(150, 200, 250),
        decision_targets=(150, 200, 250),
    ))
