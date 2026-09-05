"""Frozen candidate roots for the MF-Direct read-only contract census."""

from __future__ import annotations


CONTRACT_CANDIDATES = (
    # D0 root, class, IBKR request symbol, exchange, expression, required trading class.
    ("ES", "equity", "ES", "CME", "standard", "ES"),
    ("ES", "equity", "MES", "CME", "micro", "MES"),
    ("NQ", "equity", "NQ", "CME", "standard", "NQ"),
    ("NQ", "equity", "MNQ", "CME", "micro", "MNQ"),
    ("ZT", "rates", "ZT", "CBOT", "standard", "ZT"),
    ("ZF", "rates", "ZF", "CBOT", "standard", "ZF"),
    ("ZN", "rates", "ZN", "CBOT", "standard", "ZN"),
    ("ZB", "rates", "ZB", "CBOT", "standard", "ZB"),
    ("6E", "fx", "EUR", "CME", "standard", "6E"),
    ("6E", "fx", "M6E", "CME", "micro_candidate", "M6E"),
    ("6J", "fx", "JPY", "CME", "standard", "6J"),
    ("6J", "fx", "MJY", "CME", "micro_candidate", "MJY"),
    ("6B", "fx", "GBP", "CME", "standard", "6B"),
    ("6B", "fx", "M6B", "CME", "micro_candidate", "M6B"),
    ("CL", "commodities", "CL", "NYMEX", "standard", "CL"),
    ("CL", "commodities", "MCL", "NYMEX", "micro_candidate", "MCL"),
    ("GC", "commodities", "GC", "COMEX", "standard", "GC"),
    ("GC", "commodities", "MGC", "COMEX", "micro_candidate", "MGC"),
    ("SI", "commodities", "SI", "COMEX", "standard", "SI"),
    ("SI", "commodities", "SI", "COMEX", "micro_candidate", "SIL"),
    ("NG", "commodities", "NG", "NYMEX", "standard", "NG"),
    ("NG", "commodities", "QG", "NYMEX", "mini_candidate", "QG"),
    ("HG", "commodities", "HG", "COMEX", "standard", "HG"),
    ("HG", "commodities", "MHG", "COMEX", "micro_candidate", "MHG"),
    ("ZC", "commodities", "ZC", "CBOT", "standard", "ZC"),
)


def validate_candidates() -> None:
    if len(CONTRACT_CANDIDATES) != len(set(CONTRACT_CANDIDATES)):
        raise ValueError("contract candidates are duplicated")
    underlying = {row[0] for row in CONTRACT_CANDIDATES}
    if underlying != {"ES", "NQ", "ZT", "ZF", "ZN", "ZB", "6E", "6J", "6B", "CL", "GC", "SI", "NG", "HG", "ZC"}:
        raise ValueError("contract census does not cover the D0 universe")
    for source, asset_class, root, exchange, expression, trading_class in CONTRACT_CANDIDATES:
        if not all(
            isinstance(value, str) and value
            for value in (source, asset_class, root, exchange, expression, trading_class)
        ):
            raise ValueError("contract candidate fields must be nonempty strings")
