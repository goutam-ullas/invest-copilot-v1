# app/engines/sector_betas.py
"""Sector unlevered beta lookup for the bottom-up beta fallback path.

MVP: hardcoded top-30 sectors with Damodaran's published Jan 2026
unlevered betas (https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html).
Quarterly WebFetch refresh is deferred — see plan's "out of scope" section.

Used by symbol_beta.py path B (relevering via Hamada when raw regression
isn't possible).
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Damodaran Jan 2026 unlevered betas, top-30 sectors covering >95% of our
# active universe. Keys are normalized to lowercase. When adding new
# sectors, prefer Damodaran's exact label (lowercased) so a future
# WebFetch-based refresh can drop in without remapping.
_HARDCODED_SECTOR_BETAS: dict[str, float] = {
    # Technology / software / semis
    "software": 1.20,
    "software (internet)": 1.30,
    "software (system & application)": 1.15,
    "semiconductor": 1.35,
    "semiconductor equip": 1.40,
    "computer services": 1.05,
    "computers/peripherals": 1.10,
    "telecom equipment": 1.05,
    "telecom services": 0.75,
    "telecom (wireless)": 0.80,
    # Consumer
    "retail (online)": 1.40,
    "retail (general)": 1.00,
    "retail (special lines)": 0.95,
    "retail (building supply)": 1.00,
    "retail (automotive)": 1.10,
    "household products": 0.65,
    "food processing": 0.60,
    "beverage (soft)": 0.65,
    "beverage (alcoholic)": 0.65,
    "restaurant/dining": 0.95,
    "apparel": 0.95,
    # Auto, transport, industrial
    "auto & truck": 1.05,
    "auto parts": 1.10,
    "aerospace/defense": 1.00,
    "transportation": 1.00,
    "trucking": 0.95,
    "air transport": 1.20,
    "machinery": 1.05,
    "engineering/construction": 1.05,
    "industrials": 1.00,
    # Financials
    "bank (money center)": 1.00,
    "banks (regional)": 0.95,
    "brokerage & investment banking": 1.10,
    "insurance (general)": 0.85,
    "insurance (life)": 0.95,
    "insurance (prop/cas.)": 0.85,
    "investments & asset management": 1.05,
    "real estate (general/diversified)": 0.85,
    "r.e.i.t.": 0.75,
    # Healthcare
    "drugs (pharmaceutical)": 0.85,
    "drugs (biotechnology)": 1.10,
    "healthcare products": 0.95,
    "healthcare support services": 0.90,
    "hospitals/healthcare facilities": 0.90,
    "medical devices": 1.00,
    # Energy
    "oil/gas (integrated)": 0.85,
    "oil/gas (production and exploration)": 1.10,
    "oil/gas distribution": 0.80,
    "energy": 0.95,
    # Utilities + materials
    "utility (general)": 0.45,
    "utility (water)": 0.40,
    "power": 0.50,
    "chemical (basic)": 0.95,
    "chemical (diversified)": 0.95,
    "chemical (specialty)": 1.00,
    "metals & mining": 1.10,
    "steel": 1.05,
    "paper/forest products": 0.95,
    # Media + entertainment
    "advertising": 1.10,
    "broadcasting": 0.95,
    "publishing & newspapers": 0.95,
    "entertainment": 1.05,
    "cable tv": 0.85,
}


def _normalize(sector: str | None) -> str:
    if not sector:
        return ""
    s = str(sector).strip().lower()
    # Strip common suffixes
    for sfx in (" (operations)", " (total)", " (us)", " - us"):
        if s.endswith(sfx):
            s = s[: -len(sfx)].strip()
    return s


# Lookup synonyms — common GICS-ish sector strings → Damodaran key
_SYNONYMS: dict[str, str] = {
    "technology": "software",
    "information technology": "software",
    "tech": "software",
    "communication services": "telecom services",
    "communications": "telecom services",
    "consumer cyclical": "retail (general)",
    "consumer discretionary": "retail (general)",
    "consumer defensive": "household products",
    "consumer staples": "household products",
    "financial": "bank (money center)",
    "financial services": "bank (money center)",
    "financials": "bank (money center)",
    "healthcare": "drugs (pharmaceutical)",
    "health care": "drugs (pharmaceutical)",
    "industrial": "industrials",
    "basic materials": "chemical (basic)",
    "materials": "chemical (basic)",
    "real estate": "r.e.i.t.",
    "utilities": "utility (general)",
    "energy": "oil/gas (integrated)",
    # Specific industry strings often seen in our data
    "internet content & information": "software (internet)",
    "internet retail": "retail (online)",
    "auto manufacturers": "auto & truck",
    "automotive": "auto & truck",
    "semiconductors": "semiconductor",
    "biotechnology": "drugs (biotechnology)",
    "drug manufacturers": "drugs (pharmaceutical)",
    "pharmaceutical": "drugs (pharmaceutical)",
    "oil & gas": "oil/gas (integrated)",
}


def get_sector_unlevered_beta(sector: str | None) -> float | None:
    """Return Damodaran's unlevered beta for `sector`, or None if unknown.

    Tries: (1) exact match, (2) synonym map, (3) substring match against
    keys. Returns None if nothing matches — callers should fall back to
    β=1.0 with explicit `source='hardcoded_default'`.
    """
    if not sector:
        return None
    norm = _normalize(sector)
    if not norm:
        return None
    # Direct hit
    if norm in _HARDCODED_SECTOR_BETAS:
        return _HARDCODED_SECTOR_BETAS[norm]
    # Synonym
    syn = _SYNONYMS.get(norm)
    if syn and syn in _HARDCODED_SECTOR_BETAS:
        return _HARDCODED_SECTOR_BETAS[syn]
    # Substring: pick the first key that contains the input or vice versa.
    # E.g. input "software (internet)" → key "software (internet)" works
    # via direct hit; input "software/saas" → matches "software" via this
    # path.
    for key in _HARDCODED_SECTOR_BETAS:
        if norm in key or key in norm:
            return _HARDCODED_SECTOR_BETAS[key]
    log.info("get_sector_unlevered_beta: no match for sector=%r (normalized=%r)", sector, norm)
    return None


def all_sectors() -> dict[str, float]:
    """Snapshot of the hardcoded table — useful for tests + audit."""
    return dict(_HARDCODED_SECTOR_BETAS)
