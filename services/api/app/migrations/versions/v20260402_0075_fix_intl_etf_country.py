"""Fix international ETF country classification + seed total_holdings.

1. International ETFs were hardcoded to country='United States' in v0046.
   This broke geography_weights (showed 100% US) and rebalancing suggestions.

2. total_holdings was NULL for all ETFs because yfinance fetch hadn't run.
   Seed known values so look-through concentration reports accurate counts.
"""
from __future__ import annotations
from sqlalchemy import text


# Known total holdings for common ETFs (source: Yahoo Finance, April 2026)
_KNOWN_TOTAL_HOLDINGS = {
    "VOO": 503, "SPY": 503, "IVV": 503, "VTI": 3637, "ITOT": 3637,
    "SCHD": 103, "QQQ": 101, "VGT": 313, "XLK": 65,
    "VXUS": 3897, "VEA": 3940, "VWO": 4623, "IXUS": 4552,
    "EFA": 783, "IEMG": 2765,
    "JEPI": 130, "SCHB": 2468, "IWM": 1942,
    "VTV": 341, "VUG": 209, "VT": 9774,
    "BND": 17243, "AGG": 12070, "TLT": 41, "SHY": 60,
    "VNQ": 156, "XLRE": 31,
    "XLE": 23, "XLF": 73, "XLV": 64, "XLI": 79,
    "XLP": 38, "XLY": 52, "XLC": 27, "XLB": 28, "XLU": 32,
    "VFH": 395, "VHT": 418,
}


def upgrade(conn) -> None:
    # Fix 1: International ETF country classification
    conn.execute(text("""
        UPDATE etf_reference
        SET country = 'International'
        WHERE LOWER(sector) = 'international'
          AND (country = 'United States' OR country IS NULL)
    """))

    conn.execute(text("""
        UPDATE etf_reference
        SET country = 'International'
        WHERE LOWER(industry) LIKE '%international%'
          AND (country = 'United States' OR country IS NULL)
    """))

    # Fix 2: Seed total_holdings for common ETFs (only if still NULL)
    for sym, count in _KNOWN_TOTAL_HOLDINGS.items():
        conn.execute(text(
            "UPDATE etf_reference SET total_holdings = :cnt "
            "WHERE symbol = :sym AND total_holdings IS NULL"
        ), {"sym": sym, "cnt": count})
