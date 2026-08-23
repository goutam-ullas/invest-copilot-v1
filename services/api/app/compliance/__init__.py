"""Runtime enforcement of the product's advice perimeter."""

from __future__ import annotations

from .perimeter import (
    AUTHORITY,
    PROHIBITED_KEYS,
    Finding,
    PerimeterViolation,
    assert_no_recommendation,
    scan,
    with_authority,
)

__all__ = [
    "AUTHORITY",
    "PROHIBITED_KEYS",
    "Finding",
    "PerimeterViolation",
    "assert_no_recommendation",
    "scan",
    "with_authority",
]
