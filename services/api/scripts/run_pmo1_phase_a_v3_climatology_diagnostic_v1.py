#!/usr/bin/env python3
"""Fixed entry point for a separately authorized aggregate diagnostic."""

from __future__ import annotations

import sys

sys.path.insert(0, "${PROJECT_ROOT}/services/api")

from app.fund_policy import pmo1_phase_a_v3_climatology_diagnostic_v1 as diagnostic


def main() -> int:
    return diagnostic.main()


if __name__ == "__main__":
    main()
