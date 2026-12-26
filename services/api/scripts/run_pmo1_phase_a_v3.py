#!/usr/bin/env python3
"""Fixed entry point for the separately authorized PMO1 Phase A attempt."""

from __future__ import annotations

import sys

sys.path.insert(0, "${PROJECT_ROOT}/services/api")

from app.fund_policy import pmo1_phase_a_runner_v3 as runner


def main() -> int:
    return runner.main()


if __name__ == "__main__":
    main()
