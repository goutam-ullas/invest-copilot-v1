"""Symbol → asset-class classification + class-specific risk parameters.

Phase 7.55-D1: bond ETFs in the user's portfolio are currently silently
treated as equities by the stress engine (multiplied by an equity beta
× market_shock). This module gives the stress + replay + MC engines a
proper class label so each holding gets the right shock model:

    equity            beta × market_shock        (legacy)
    bond_treasury     -duration × rates_bp/10000 (rates only)
    bond_ig           -duration × rates_bp/10000
                      + -credit_dur × credit_bp/10000
    bond_hy           same shape, larger credit duration
    cash              ~0 shock under all scenarios
    commodity         own historical beta (no factor decomp yet)
    intl_equity       beta × market_shock + FX overlay (Phase D2)

Classification source priority:
    1. `etf_reference` table (canonical, populated from FMP enrichment)
    2. Hardcoded fallback table for common symbols (defensive — works
       even if the DB lookup fails or the row is missing)
    3. Default to "equity"

Duration values for bond ETFs are sourced from current iShares /
Vanguard fact-sheet mid-points (effective duration). Numbers are
intentionally conservative; these drive stress-test math, not
principal preservation, so coarse-but-defensible beats brittle
exactness.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import text


AssetClass = Literal[
    "equity",
    "bond_treasury",
    "bond_ig",
    "bond_hy",
    "cash",
    "commodity",
    "intl_equity",
    "volatility",
]


# Hardcoded fallback when etf_reference doesn't have a row.
# Keep names lower-case-insensitive at lookup time.
_FALLBACK_CLASS: dict[str, AssetClass] = {
    # Treasury bond ETFs (rates-only, no credit spread)
    "AGG": "bond_treasury", "BND": "bond_treasury",
    "IEF": "bond_treasury", "TLT": "bond_treasury",
    "SHY": "bond_treasury", "TIP": "bond_treasury",
    "VGIT": "bond_treasury", "VGSH": "bond_treasury",
    "VGLT": "bond_treasury", "GOVT": "bond_treasury",
    "SCHO": "bond_treasury", "SCHR": "bond_treasury",
    # Cash equivalents
    "BIL": "cash", "SHV": "cash", "SGOV": "cash",
    # Investment-grade corporate bond ETFs
    "LQD": "bond_ig", "VCIT": "bond_ig", "VCSH": "bond_ig",
    "VCLT": "bond_ig", "IGLB": "bond_ig",
    # High-yield corporate bond ETFs
    "HYG": "bond_hy", "JNK": "bond_hy", "USHY": "bond_hy",
    "HYLB": "bond_hy", "SHYG": "bond_hy",
    # Commodity ETFs
    "GLD": "commodity", "SLV": "commodity", "USO": "commodity",
    "UNG": "commodity", "DBC": "commodity", "PDBC": "commodity",
    "IAU": "commodity",
    # International equity ETFs (Phase D2 will add FX overlay)
    "VXUS": "intl_equity", "EFA": "intl_equity", "EEM": "intl_equity",
    "IEFA": "intl_equity", "IEMG": "intl_equity", "VWO": "intl_equity",
    "ACWI": "intl_equity", "VEU": "intl_equity",
    # Volatility ETFs
    "VXX": "volatility", "UVXY": "volatility", "SVXY": "volatility",
}


# Effective duration for rates sensitivity (years). Bond price change
# under +Δy (in decimal yield) ≈ -duration × Δy. So a 100bp rate move
# ⇒ AGG (D=6) loses ~6%.
RATES_DURATION: dict[str, float] = {
    # Treasury intermediate
    "AGG": 6.0, "BND": 6.5, "GOVT": 6.0,
    # Treasury short
    "SHY": 1.8, "VGSH": 1.9, "SCHO": 1.8,
    # Treasury intermediate
    "IEF": 7.5, "VGIT": 7.0, "SCHR": 5.0,
    # Treasury long
    "TLT": 17.0, "VGLT": 16.5,
    # TIPS (real-rate duration is similar)
    "TIP": 7.0,
    # Cash equivalents
    "BIL": 0.1, "SHV": 0.3, "SGOV": 0.1,
    # IG corp
    "LQD": 8.5, "VCIT": 6.5, "VCSH": 2.7, "VCLT": 13.0, "IGLB": 14.0,
    # HY corp (lower duration than IG)
    "HYG": 4.0, "JNK": 4.0, "USHY": 4.0, "HYLB": 4.0, "SHYG": 2.0,
}


# Credit-spread duration (years). Same shape as rates_duration but
# applied to credit_bp (HY-IG spread move). Treasury ETFs have ~0
# credit duration — they don't move with credit spreads.
CREDIT_DURATION: dict[str, float] = {
    # Treasury — minimal credit exposure
    "AGG": 0.5,  # AGG holds some agency MBS + corp at the margin
    "BND": 0.5,
    "GOVT": 0.0, "IEF": 0.0, "TLT": 0.0, "SHY": 0.0, "TIP": 0.0,
    "VGIT": 0.0, "VGSH": 0.0, "VGLT": 0.0, "SCHO": 0.0, "SCHR": 0.0,
    "BIL": 0.0, "SHV": 0.0, "SGOV": 0.0,
    # IG corp — meaningful credit duration
    "LQD": 8.0, "VCIT": 6.0, "VCSH": 2.5, "VCLT": 12.0, "IGLB": 13.0,
    # HY corp — moderate credit duration (offset by higher coupons)
    "HYG": 4.0, "JNK": 4.0, "USHY": 4.0, "HYLB": 4.0, "SHYG": 2.0,
}


def classify_symbol(symbol: str, conn=None) -> AssetClass:
    """Return the asset class for a symbol.

    Priority: etf_reference DB row → hardcoded fallback → "equity".
    Pass `conn` to use an existing SQLAlchemy connection; omit to
    skip the DB lookup (returns fallback / "equity" only).
    """
    sym_u = (symbol or "").upper().strip()
    if not sym_u:
        return "equity"

    if conn is not None:
        try:
            row = conn.execute(text("""
                SELECT asset_class FROM etf_reference
                WHERE symbol = :sym LIMIT 1
            """), {"sym": sym_u}).fetchone()
            if row and row[0]:
                cls = str(row[0]).strip()
                if cls == "Equity":
                    return "equity"
                if cls in ("Bond", "Fixed Income"):
                    # Need finer-grained classification — fall through to
                    # the hardcoded table for the bond sub-class.
                    return _FALLBACK_CLASS.get(sym_u, "bond_ig")
                if cls == "Money Market":
                    return "cash"
                if cls == "Commodities":
                    return "commodity"
        except Exception:
            pass

    return _FALLBACK_CLASS.get(sym_u, "equity")


def bond_shock(
    symbol: str,
    *,
    rates_bp: float,
    credit_bp: float,
) -> float:
    """Return the price-change percentage for a bond ETF under the
    given factor moves. Uses standard duration math:

        Δprice ≈ -duration_rates × Δy_rates - duration_credit × Δy_credit

    Inputs in basis points; output is a return (e.g. -0.12 for -12%).
    Falls back to a mid-duration estimate (D=5) if the symbol isn't in
    the duration table.
    """
    sym_u = (symbol or "").upper().strip()
    rd = RATES_DURATION.get(sym_u, 5.0)
    cd = CREDIT_DURATION.get(sym_u, 0.5)
    return -(rd * rates_bp + cd * credit_bp) / 10000.0


def is_bond(asset_class: AssetClass) -> bool:
    return asset_class in ("bond_treasury", "bond_ig", "bond_hy")


def is_cash(asset_class: AssetClass) -> bool:
    return asset_class == "cash"


# Phase 7.55-D2: FX exposure for international equity ETFs.
# When USD strengthens, USD-denominated international equity ETFs lose
# ground roughly 1-for-1 on the FX dimension (foreign stocks price in
# foreign currency, the conversion to USD shrinks). Real FX betas vary
# by country mix (developed-market ETFs ~0.7, emerging-market ~0.9-1.0
# due to local-currency volatility). Conservative defaults:
INTL_FX_BETA: dict[str, float] = {
    # Developed markets — moderate FX sensitivity (~0.7 vs USD)
    "VXUS": 0.85,  # Total ex-US (mix of dev + EM)
    "EFA": 0.75,   # MSCI EAFE (developed)
    "IEFA": 0.75,
    "VEU": 0.85,
    "ACWI": 0.50,  # All-country including US (mostly US)
    # Emerging markets — higher FX sensitivity
    "EEM": 0.95,
    "IEMG": 0.95,
    "VWO": 0.95,
}


def fx_shock(symbol: str, *, usd_strength_bp: float) -> float:
    """Return the FX-driven price-change percentage for an international
    equity ETF given a USD-strength move (in basis points of DXY/UUP).

    Sign convention: positive `usd_strength_bp` = USD rallies, which
    REDUCES the USD value of foreign equity holdings. Output is a
    return (e.g. -0.04 for -4% on a +500bp USD rally with β_FX=0.8).
    """
    sym_u = (symbol or "").upper().strip()
    fx_beta = INTL_FX_BETA.get(sym_u, 0.80)
    return -fx_beta * usd_strength_bp / 10000.0
