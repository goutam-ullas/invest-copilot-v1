#!/usr/bin/env python3
"""Dormant PMO1 Phase B binding-publication launcher."""

from __future__ import annotations

from app.fund_policy.pmo1_phase_b_binding_publisher_v1 import production_main_guard


def main() -> int:
    production_main_guard()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
