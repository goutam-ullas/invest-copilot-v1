# app/engines/expectations/sector_taxonomy.py
"""Sector taxonomy — the single canonicalizer for the Expectations Engine's
SECTOR-CYCLE conditioner (Factor #2).

The audit that motivated Factor #2 found the sector label is FRAGMENTED across
the data sources: GICS-style strings ("Information Technology", "Health Care",
"Consumer Discretionary", "Consumer Staples") coexist with vendor/FMP strings
("Technology", "Healthcare", "Consumer Cyclical", "Consumer Defensive",
"Financial Services", "Basic Materials"). The cohort layer already tolerates
this (it norm_sector()s to a trimmed string used verbatim as a cohort key), but
the sector-cycle conditioner needs a CANONICAL label that keys the sector-ETF
map (base_rate_engine._SECTOR_ETF) — otherwise "Technology" and "Information
Technology" would resolve different (or no) ETFs and the extension read would
silently drop.

This module is the SINGLE SOURCE OF TRUTH for that canonicalization, built ON
TOP of the existing base_rate_engine primitives (norm_sector + _SECTOR_ETF) so
there is exactly one alias table in the codebase. normalize_sector() maps any
recognized vendor variant onto the canonical GICS-ish label that is a valid
_SECTOR_ETF key; unrecognized strings pass through norm_sector() unchanged
(so a novel sector still produces a stable cohort-style key, just without an
ETF). Never raises.
"""
from __future__ import annotations

import logging

from . import base_rate_engine as bre

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical alias map — every _SECTOR_ETF key that shares an ETF is folded onto
# ONE canonical label (the GICS-ish spelling), so normalize_sector() always
# emits a label that is BOTH a valid _SECTOR_ETF key AND stable across the
# vendor spellings. Derived FROM _SECTOR_ETF (single source of truth): the
# canonical label for each ETF is the first GICS-style key below; every other
# _SECTOR_ETF key that maps to the same ETF is an alias of it.
#
# Built at import time from base_rate_engine._SECTOR_ETF so a future ETF-map
# edit can't drift out of sync: for each ETF we pick a canonical label, then
# every _SECTOR_ETF key with that ETF aliases to the canonical.
# ---------------------------------------------------------------------------

# The canonical spelling we PREFER for each ETF (GICS-ish). Any _SECTOR_ETF key
# pointing at the ETF but not equal to this becomes an alias → canonical.
_CANONICAL_FOR_ETF = {
    "XLK": "Information Technology",
    "XLV": "Health Care",
    "XLF": "Financials",
    "XLE": "Energy",
    "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples",
    "XLI": "Industrials",
    "XLB": "Materials",
    "XLU": "Utilities",
    "XLRE": "Real Estate",
    "XLC": "Communication Services",
}


def _build_alias_map() -> dict[str, str]:
    """{lowercased raw sector variant → canonical label}. Built from
    _SECTOR_ETF so it can never drift from the ETF table."""
    out: dict[str, str] = {}
    for raw_key, etf in bre._SECTOR_ETF.items():
        canonical = _CANONICAL_FOR_ETF.get(etf, raw_key)
        out[raw_key.strip().lower()] = canonical
    # ensure each canonical maps to itself even if it was never a _SECTOR_ETF
    # key (defensive; all _CANONICAL_FOR_ETF values ARE keys today).
    for canonical in _CANONICAL_FOR_ETF.values():
        out.setdefault(canonical.strip().lower(), canonical)
    return out


_ALIAS_MAP = _build_alias_map()


def normalize_sector(raw: str | None) -> str:
    """Canonical sector label for `raw`, resolving the vendor fragmentation
    (Technology≡Information Technology, Financials≡Financial Services,
    Healthcare≡Health Care, Consumer Cyclical≡Consumer Discretionary,
    Consumer Defensive≡Consumer Staples, Basic Materials≡Materials, …).

    Recognized variants map to a canonical label that is a valid _SECTOR_ETF
    key. Unrecognized strings fall through base_rate_engine.norm_sector()
    unchanged (stable cohort-style key, no ETF). Never raises."""
    base = bre.norm_sector(raw)  # trims / "UNKNOWN" for blank
    return _ALIAS_MAP.get(base.strip().lower(), base)


def sector_etf(canonical: str | None) -> str | None:
    """Sector-SPDR ETF ticker for a canonical sector, or None. Thin wrapper
    over base_rate_engine._SECTOR_ETF; accepts either a canonical or a raw
    variant (it normalizes first). Never raises."""
    if not canonical:
        return None
    return bre._SECTOR_ETF.get(normalize_sector(canonical))


def all_sectors() -> list[str]:
    """The canonical sector universe (one label per sector-SPDR ETF) — used to
    build the cross-sector extension panel. Stable, sorted, no duplicates."""
    return sorted(set(_CANONICAL_FOR_ETF.values()))


def resolve_levels(sector: str | None, industry: str | None) -> list[dict]:
    """Ordered shrinkage fallback chain for the sector-cycle tilt, most-specific
    first, mirroring base_rate_engine.cohort_levels' structure:

        [{'level':'industry','key':<industry>},   # only when industry present
         {'level':'sector',  'key':<canonical>},
         {'level':'market',  'key':None}]

    The industry level is included ONLY when `industry` is non-null/non-blank
    (the live industry_outlook overlay); otherwise the chain is sector→market.
    Never raises."""
    chain: list[dict] = []
    ind = (industry or "").strip()
    if ind:
        chain.append({"level": "industry", "key": ind})
    chain.append({"level": "sector", "key": normalize_sector(sector)})
    chain.append({"level": "market", "key": None})
    return chain
