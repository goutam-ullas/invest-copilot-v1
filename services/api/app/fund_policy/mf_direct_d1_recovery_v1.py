"""Bounded smaller-contract candidates for MF-Direct implementation recovery."""

from __future__ import annotations


RECOVERY_CANDIDATES = (
    # D0 root, class, request symbol, exchange, trading class, economic relation.
    ("ZT", "rates", "2YY", "CBOT", "2YY", "yield_inverse_candidate"),
    ("ZF", "rates", "5YY", "CBOT", "5YY", "yield_inverse_candidate"),
    ("ZN", "rates", "10Y", "CBOT", "10Y", "yield_inverse_candidate"),
    ("ZB", "rates", "30Y", "CBOT", "30Y", "yield_inverse_candidate"),
    ("ZN", "rates", "MTN", "CBOT", "MTN", "micro_ultra_price_basis_candidate"),
    ("ZB", "rates", "MWN", "CBOT", "MWN", "micro_ultra_price_basis_candidate"),
    ("ZC", "commodities", "MZC", "CBOT", "MZC", "micro_price_candidate"),
)


def validate_recovery_candidates() -> None:
    if len(RECOVERY_CANDIDATES) != len(set(RECOVERY_CANDIDATES)):
        raise ValueError("recovery candidates are duplicated")
    if {row[0] for row in RECOVERY_CANDIDATES} != {"ZT", "ZF", "ZN", "ZB", "ZC"}:
        raise ValueError("recovery candidates exceed or omit the bounded roots")
    if any(row[3] != "CBOT" for row in RECOVERY_CANDIDATES):
        raise ValueError("recovery candidates must use the verified CBOT exchange")
