#!/usr/bin/env python3
"""Permanently dormant PMO1 Phase B execution-binding consumer."""

from __future__ import annotations

from app.fund_policy.pmo1_phase_b_prefix_v1 import (
    PrefixConstructionError,
    consume_completed_execution_binding,
)


def main(argv: list[str] | None = None) -> int:
    if argv:
        raise PrefixConstructionError("binding-only consumer accepts no caller overrides")
    consume_completed_execution_binding()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
