"""
GICS sector overrides for stocks that FMP misclassifies.

FMP sometimes uses non-standard sector/industry labels. This module provides
a canonical GICS-aligned override that takes precedence over any data source.

Usage:
    from app.data.sector_overrides import apply_sector_override
    sector, industry = apply_sector_override("UBER", fmp_sector, fmp_industry)
"""
from __future__ import annotations


# Canonical GICS sector + industry overrides.
# Only add entries where FMP is known to deviate from GICS.
# Ref: MSCI GICS effective 2023-03-17
SECTOR_OVERRIDES: dict[str, dict[str, str]] = {
    # FMP says "Technology / Software - Application" — GICS says Industrials > Ground Transportation
    "UBER": {"sector": "Industrials", "industry": "Ground Transportation"},
    # FMP says "Technology / Software - Application" — GICS says Industrials > Ground Transportation
    "LYFT": {"sector": "Industrials", "industry": "Ground Transportation"},
    # FMP sometimes misclassifies as Technology
    "ABNB": {"sector": "Consumer Cyclical", "industry": "Travel Services"},
    # Block Inc — FMP sometimes says "Financial Services" but GICS has it in Technology
    "XYZ":  {"sector": "Technology", "industry": "Transaction & Payment Processing Services"},
    # DoorDash — FMP sometimes says "Technology"
    "DASH": {"sector": "Consumer Cyclical", "industry": "Internet Retail"},
    # Spotify — FMP says "Technology" — GICS says Communication Services
    "SPOT": {"sector": "Communication Services", "industry": "Entertainment"},
    # Ferrari — verify GICS: Consumer Cyclical > Auto Manufacturers
    "RACE": {"sector": "Consumer Cyclical", "industry": "Auto Manufacturers"},
    # MercadoLibre — Consumer Cyclical > Internet Retail per GICS
    "MELI": {"sector": "Consumer Cyclical", "industry": "Internet Retail"},
}


def apply_sector_override(
    symbol: str,
    sector: str | None = None,
    industry: str | None = None,
) -> tuple[str, str]:
    """
    Apply GICS override if one exists for the symbol.
    Returns (sector, industry) — always strings, never None.
    """
    sym = (symbol or "").upper().strip()
    override = SECTOR_OVERRIDES.get(sym)
    if override:
        return override["sector"], override.get("industry", industry or "")
    return sector or "Unknown", industry or ""
