#!/usr/bin/env python3
"""Run the authorized synthetic-only PMO1 Phase B size gate."""

from __future__ import annotations

import json
import sys

sys.path.insert(0, "${PROJECT_ROOT}/services/api")

from app.fund_policy.pmo1_phase_b_size_gate_v1 import evaluate_size_gate
from app.fund_policy.pmo1_phase_b_runtime_v1 import authenticate_runtime


def main() -> int:
    runtime = authenticate_runtime()
    result = evaluate_size_gate()
    result = {**result, "runtime_identity": runtime}
    print(json.dumps(result, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
    return 0 if result["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
