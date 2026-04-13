"""Withholding tax rates — treaty-based dividend withholding lookup + PFIC warnings.

Advisory-only — the LLM uses these notes for context. No actual tax computation.
All functions return dict|None or str|None. Never raise.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

WITHHOLDING_ENABLED = os.getenv("WITHHOLDING_RATES_ENABLED", "1").lower() in ("1", "true", "yes")


# ---------------------------------------------------------------------------
# Treaty withholding rates on dividends
# (source_region, investor_residence) → {rate, treaty, note}
# Rates are approximate treaty rates for portfolio dividends.
# ---------------------------------------------------------------------------

_WITHHOLDING: dict[tuple[str, str], dict[str, Any]] = {
    # US source → various residences
    ("US", "US"): {"rate": 0.0, "treaty": "domestic", "note": "No withholding (domestic)."},
    ("US", "GB"): {"rate": 0.15, "treaty": "US-UK", "note": "15% withholding (US-UK treaty). Foreign tax credit may apply on UK return."},
    ("US", "FR"): {"rate": 0.15, "treaty": "US-France", "note": "15% withholding (US-France treaty)."},
    ("US", "DE"): {"rate": 0.15, "treaty": "US-Germany", "note": "15% withholding (US-Germany treaty)."},
    ("US", "NL"): {"rate": 0.15, "treaty": "US-Netherlands", "note": "15% withholding (US-NL treaty)."},
    ("US", "IT"): {"rate": 0.15, "treaty": "US-Italy", "note": "15% withholding (US-Italy treaty)."},
    ("US", "ES"): {"rate": 0.15, "treaty": "US-Spain", "note": "15% withholding (US-Spain treaty)."},
    ("US", "IE"): {"rate": 0.15, "treaty": "US-Ireland", "note": "15% withholding (US-Ireland treaty)."},
    ("US", "SE"): {"rate": 0.15, "treaty": "US-Sweden", "note": "15% withholding (US-Sweden treaty)."},
    ("US", "CH"): {"rate": 0.15, "treaty": "US-Switzerland", "note": "15% withholding (US-Switzerland treaty)."},
    ("US", "JP"): {"rate": 0.10, "treaty": "US-Japan", "note": "10% withholding (US-Japan treaty)."},
    ("US", "IN"): {"rate": 0.25, "treaty": "US-India", "note": "25% withholding (US-India treaty)."},
    ("US", "AU"): {"rate": 0.15, "treaty": "US-Australia", "note": "15% withholding (US-Australia treaty)."},
    ("US", "CA"): {"rate": 0.15, "treaty": "US-Canada", "note": "15% withholding (US-Canada treaty)."},
    ("US", "SG"): {"rate": 0.15, "treaty": "US-Singapore", "note": "15% withholding (US-Singapore treaty)."},
    ("US", "HK"): {"rate": 0.30, "treaty": "none", "note": "30% default withholding (no US-HK treaty)."},

    # UK source → various residences (UK has NO dividend withholding)
    ("UK", "US"): {"rate": 0.0, "treaty": "n/a", "note": "UK has no dividend withholding tax."},
    ("UK", "GB"): {"rate": 0.0, "treaty": "domestic", "note": "No withholding (domestic)."},

    # EU source → various residences (approximations)
    ("EU", "US"): {"rate": 0.15, "treaty": "varies", "note": "~15% typical treaty rate. Varies by EU country."},
    ("EU", "GB"): {"rate": 0.15, "treaty": "varies", "note": "~15% typical rate. Check specific country treaty."},
    ("EU", "EU"): {"rate": 0.0, "treaty": "EU directive", "note": "Generally 0% within EU for qualifying holdings."},

    # Japan source
    ("JP", "US"): {"rate": 0.10, "treaty": "US-Japan", "note": "10% withholding (US-Japan treaty)."},
    ("JP", "GB"): {"rate": 0.10, "treaty": "UK-Japan", "note": "10% withholding (UK-Japan treaty)."},

    # Hong Kong source (no dividend withholding)
    ("HK", "US"): {"rate": 0.0, "treaty": "n/a", "note": "Hong Kong has no dividend withholding tax."},
    ("HK", "GB"): {"rate": 0.0, "treaty": "n/a", "note": "Hong Kong has no dividend withholding tax."},

    # Singapore source (no dividend withholding)
    ("SG", "US"): {"rate": 0.0, "treaty": "n/a", "note": "Singapore has no dividend withholding tax."},
    ("SG", "GB"): {"rate": 0.0, "treaty": "n/a", "note": "Singapore has no dividend withholding tax."},
}

# NRA (Non-Resident Alien) default withholding on US dividends
_NRA_DEFAULT_RATE = 0.30

# NRA treaty-reduced rates (citizenship → rate)
_NRA_TREATY_RATES: dict[str, float] = {
    "GB": 0.15,
    "FR": 0.15,
    "DE": 0.15,
    "NL": 0.15,
    "JP": 0.10,
    "IN": 0.25,
    "CA": 0.15,
    "AU": 0.15,
    "SG": 0.15,
}


# ---------------------------------------------------------------------------
# Exchange region lookup
# ---------------------------------------------------------------------------

# Suffix → source region for withholding lookup
_SUFFIX_TO_REGION: dict[str, str] = {
    "": "US",  # no suffix = US
    ".L": "UK",
    ".AS": "EU",
    ".PA": "EU",
    ".DE": "EU",
    ".MI": "EU",
    ".MC": "EU",
    ".BR": "EU",
    ".VI": "EU",
    ".HE": "EU",
    ".ST": "EU",
    ".CO": "EU",
    ".OL": "EU",
    ".LS": "EU",
    ".T": "JP",
    ".HK": "HK",
    ".SI": "SG",
}


def _get_symbol_region(symbol: str) -> str:
    """Determine source region from symbol suffix."""
    # Try exchange_registry first
    try:
        from ..data.exchange_registry import get_region_for_symbol
        region = get_region_for_symbol(symbol)
        if region:
            region_map = {"us": "US", "uk": "UK", "eu": "EU", "jp": "JP", "hk": "HK", "sg": "SG"}
            return region_map.get(region, "US")
    except Exception:
        pass

    # Fallback: parse suffix
    for suffix, region in _SUFFIX_TO_REGION.items():
        if suffix and symbol.upper().endswith(suffix):
            return region
    return "US"


def get_withholding_info(symbol: str, investor_residence: str) -> dict | None:
    """Get withholding tax info for a symbol given investor's residence country.

    Returns {"rate": float, "treaty": str, "note": str} or None.
    """
    if not WITHHOLDING_ENABLED:
        return None

    source = _get_symbol_region(symbol)
    residence = investor_residence.upper()

    # Direct lookup
    key = (source, residence)
    if key in _WITHHOLDING:
        return _WITHHOLDING[key]

    # UK has no dividend withholding to anyone
    if source == "UK":
        return {"rate": 0.0, "treaty": "n/a", "note": "UK has no dividend withholding tax."}

    # HK/SG have no dividend withholding
    if source in ("HK", "SG"):
        return {"rate": 0.0, "treaty": "n/a", "note": f"{source} has no dividend withholding tax."}

    # EU source to non-standard residence
    if source == "EU":
        return {"rate": 0.15, "treaty": "varies", "note": "~15% typical. Varies by specific EU country and treaty."}

    # US source to unknown residence
    if source == "US":
        return {"rate": 0.30, "treaty": "none/check", "note": "30% default US withholding. Check if a tax treaty exists with your country."}

    return {"rate": 0.15, "treaty": "unknown", "note": "Withholding rate varies. Check applicable tax treaty."}


def get_nra_withholding_rate(citizenship: str) -> dict:
    """Get NRA withholding rate on US dividends based on citizenship treaty.

    Returns {"rate": float, "treaty": str, "note": str}.
    """
    country = citizenship.upper()
    if country in _NRA_TREATY_RATES:
        rate = _NRA_TREATY_RATES[country]
        return {
            "rate": rate,
            "treaty": f"US-{country}",
            "note": f"{int(rate * 100)}% withholding on US dividends (treaty-reduced from 30%).",
        }
    return {
        "rate": _NRA_DEFAULT_RATE,
        "treaty": "none/default",
        "note": "30% default withholding on US dividends. Check if a tax treaty applies.",
    }


def get_portfolio_withholding_notes(
    symbols: list[str],
    investor_residence: str,
) -> list[str]:
    """Generate withholding tax notes for a portfolio, grouped by source region.

    Returns a list of advisory strings.
    """
    if not WITHHOLDING_ENABLED or not symbols:
        return []

    # Group symbols by source region
    region_symbols: dict[str, list[str]] = {}
    for sym in symbols:
        region = _get_symbol_region(sym)
        region_symbols.setdefault(region, []).append(sym)

    notes: list[str] = []
    residence = investor_residence.upper()

    for region, syms in sorted(region_symbols.items()):
        info = get_withholding_info(syms[0], residence)
        if not info:
            continue

        sym_list = ", ".join(syms[:5])
        if len(syms) > 5:
            sym_list += f" (+{len(syms) - 5} more)"

        region_label = {"US": "US-listed", "UK": "UK-listed", "EU": "EU-listed",
                        "JP": "Japan-listed", "HK": "HK-listed", "SG": "Singapore-listed"}.get(region, f"{region}-listed")

        rate_pct = int(info["rate"] * 100)
        if rate_pct == 0:
            notes.append(f"{sym_list} ({region_label}): No dividend withholding.")
        else:
            notes.append(f"{sym_list} ({region_label}): ~{rate_pct}% dividend withholding. {info['note']}")

    return notes


def get_pfic_warning(symbol: str, citizenship: str) -> str | None:
    """Return a PFIC warning if a US person holds non-US domiciled funds/ETFs.

    PFIC (Passive Foreign Investment Company) rules impose punitive taxation
    on US persons holding non-US mutual funds and ETFs.
    Returns a warning string or None.
    """
    if citizenship.upper() != "US":
        return None

    source = _get_symbol_region(symbol)
    if source == "US":
        return None

    # Check if it looks like a fund/ETF (heuristic: short symbol with suffix)
    # Real check would need fund classification data; this is advisory-only
    symbol_upper = symbol.upper()
    is_likely_fund = False

    # Common non-US ETF patterns
    fund_hints = ["ETF", "UCITS", "ISHARES", "VANGUARD", "LYXOR", "AMUNDI", "XTRACKERS"]
    for hint in fund_hints:
        if hint in symbol_upper:
            is_likely_fund = True
            break

    # Well-known non-US ETFs
    known_foreign_etfs = {
        "VWRL.L", "VWRP.L", "VUSA.L", "VUAG.L", "VHYL.L",
        "SWDA.L", "IWDA.L", "CSPX.L", "EIMI.L",
        "VEUR.L", "VERX.L",
    }
    if symbol_upper in known_foreign_etfs:
        is_likely_fund = True

    if is_likely_fund:
        return (
            f"⚠ PFIC WARNING: {symbol} appears to be a non-US domiciled fund. "
            f"US persons face punitive PFIC taxation on non-US mutual funds and ETFs. "
            f"Consider US-domiciled equivalents (e.g., VT, VXUS, VEA) to avoid PFIC rules."
        )

    return None
