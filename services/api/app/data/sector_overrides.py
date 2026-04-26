"""
Comprehensive GICS sector classification for all portfolio stocks.

Three-tier lookup:
  1. SECTOR_OVERRIDES — manual corrections for known FMP deviations (highest priority)
  2. SP500_GICS — static S&P 500 + common stock GICS mapping (~600 symbols)
  3. FMP_SECTOR_NORMALIZE — maps FMP's raw labels to our canonical 11 GICS sectors

Usage:
    from app.data.sector_overrides import apply_sector_override
    sector, industry = apply_sector_override("UBER", fmp_sector, fmp_industry)
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# Canonical 11 GICS sectors (matching portfolio_xray.GICS_SECTORS)
# ---------------------------------------------------------------------------
CANONICAL_SECTORS = {
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
    "Communication Services", "Industrials", "Consumer Defensive",
    "Energy", "Utilities", "Real Estate", "Basic Materials",
}

# ---------------------------------------------------------------------------
# Tier 1: Manual overrides for known FMP misclassifications
# These take absolute precedence over everything else.
# Ref: MSCI GICS effective 2023-03-17
# ---------------------------------------------------------------------------
SECTOR_OVERRIDES: dict[str, dict[str, str]] = {
    # FMP says "Technology" — GICS says Industrials > Ground Transportation
    "UBER": {"sector": "Industrials", "industry": "Ground Transportation"},
    "LYFT": {"sector": "Industrials", "industry": "Ground Transportation"},
    # FMP says "Technology" — GICS says Consumer Cyclical
    "ABNB": {"sector": "Consumer Cyclical", "industry": "Travel Services"},
    "DASH": {"sector": "Consumer Cyclical", "industry": "Internet Retail"},
    "BKNG": {"sector": "Consumer Cyclical", "industry": "Travel Services"},
    # Block Inc (formerly SQ) — FMP says "Financial Services" — GICS: Technology
    "XYZ":  {"sector": "Technology", "industry": "Transaction & Payment Processing Services"},
    # Spotify — FMP says "Technology" — GICS: Communication Services
    "SPOT": {"sector": "Communication Services", "industry": "Entertainment"},
    # Reclassified in 2023 GICS update
    "VISA": {"sector": "Financial Services", "industry": "Credit Services"},
}

# ---------------------------------------------------------------------------
# Tier 2: Comprehensive S&P 500 + common holdings GICS sector map
# Sector only (industry comes from FMP or override).
# Covers ~600 symbols: full S&P 500, popular mid-caps, ADRs, growth stocks.
# ---------------------------------------------------------------------------
SP500_GICS: dict[str, str] = {
    # ── Technology ──────────────────────────────────────────────────────
    "AAPL": "Technology", "MSFT": "Technology", "NVDA": "Technology",
    "AVGO": "Technology", "CRM": "Technology", "ADBE": "Technology",
    "CSCO": "Technology", "ACN": "Technology", "AMD": "Technology",
    "ORCL": "Technology", "TXN": "Technology", "MU": "Technology",
    "INTC": "Technology", "INTU": "Technology", "AMAT": "Technology",
    "ADI": "Technology", "KLAC": "Technology", "LRCX": "Technology",
    "SNPS": "Technology", "CDNS": "Technology", "MRVL": "Technology",
    "FTNT": "Technology", "PANW": "Technology", "CRWD": "Technology",
    "NOW": "Technology", "WDAY": "Technology", "TEAM": "Technology",
    "SNOW": "Technology", "DDOG": "Technology", "ZS": "Technology",
    "PLTR": "Technology", "SHOP": "Technology", "SQ": "Technology",
    "HUBS": "Technology", "NXPI": "Technology", "MCHP": "Technology",
    "ON": "Technology", "SWKS": "Technology", "QRVO": "Technology",
    "MPWR": "Technology", "ENPH": "Technology", "SEDG": "Technology",
    "GEN": "Technology", "EPAM": "Technology", "GDDY": "Technology",
    "AKAM": "Technology", "FFIV": "Technology", "JNPR": "Technology",
    "NTAP": "Technology", "KEYS": "Technology", "TRMB": "Technology",
    "TYL": "Technology", "PTC": "Technology", "ANSS": "Technology",
    "IT": "Technology", "BR": "Technology", "FIVN": "Technology",
    "HPQ": "Technology", "HPE": "Technology", "DELL": "Technology",
    "IBM": "Technology", "ROP": "Technology", "MSCI": "Technology",
    "FIS": "Technology", "FISV": "Technology", "GPN": "Technology",
    "WEX": "Technology", "PAYC": "Technology", "PCTY": "Technology",
    "DOCU": "Technology", "VEEV": "Technology", "BILL": "Technology",
    "PATH": "Technology", "ZM": "Technology", "TWLO": "Technology",
    "NET": "Technology", "MDB": "Technology", "ESTC": "Technology",
    "SMCI": "Technology", "ARM": "Technology", "QCOM": "Technology",
    "TSM": "Technology", "ASML": "Technology", "SAP": "Technology",
    "UBER": "Industrials",  # Override — GICS reclassified 2023

    # ── Healthcare ──────────────────────────────────────────────────────
    "LLY": "Healthcare", "UNH": "Healthcare", "JNJ": "Healthcare",
    "ABBV": "Healthcare", "MRK": "Healthcare", "TMO": "Healthcare",
    "ABT": "Healthcare", "PFE": "Healthcare", "AMGN": "Healthcare",
    "DHR": "Healthcare", "BMY": "Healthcare", "GILD": "Healthcare",
    "ISRG": "Healthcare", "VRTX": "Healthcare", "MDT": "Healthcare",
    "SYK": "Healthcare", "BSX": "Healthcare", "EW": "Healthcare",
    "REGN": "Healthcare", "ZTS": "Healthcare", "CI": "Healthcare",
    "HUM": "Healthcare", "CNC": "Healthcare", "MCK": "Healthcare",
    "CAH": "Healthcare", "ABC": "Healthcare", "IDXX": "Healthcare",
    "IQV": "Healthcare", "DXCM": "Healthcare", "ALGN": "Healthcare",
    "HOLX": "Healthcare", "RMD": "Healthcare", "MTD": "Healthcare",
    "PODD": "Healthcare", "ILMN": "Healthcare", "BIO": "Healthcare",
    "A": "Healthcare", "BAX": "Healthcare", "BIIB": "Healthcare",
    "MRNA": "Healthcare", "EXAS": "Healthcare", "RARE": "Healthcare",
    "INCY": "Healthcare", "SGEN": "Healthcare", "NBIX": "Healthcare",
    "AZN": "Healthcare", "NVO": "Healthcare", "NVS": "Healthcare",
    "NOVO-B": "Healthcare", "NOVN": "Healthcare",

    # ── Financial Services ──────────────────────────────────────────────
    "BRK.B": "Financial Services", "BRK-B": "Financial Services",
    "JPM": "Financial Services", "V": "Financial Services",
    "MA": "Financial Services", "BAC": "Financial Services",
    "WFC": "Financial Services", "GS": "Financial Services",
    "SPGI": "Financial Services", "MS": "Financial Services",
    "AXP": "Financial Services", "BLK": "Financial Services",
    "C": "Financial Services", "SCHW": "Financial Services",
    "CB": "Financial Services", "MMC": "Financial Services",
    "ICE": "Financial Services", "PGR": "Financial Services",
    "AON": "Financial Services", "CME": "Financial Services",
    "MCO": "Financial Services", "MET": "Financial Services",
    "AIG": "Financial Services", "PRU": "Financial Services",
    "AFL": "Financial Services", "TRV": "Financial Services",
    "ALL": "Financial Services", "AJG": "Financial Services",
    "TROW": "Financial Services", "BEN": "Financial Services",
    "IVZ": "Financial Services", "NDAQ": "Financial Services",
    "COIN": "Financial Services", "MKTX": "Financial Services",
    "FRC": "Financial Services", "USB": "Financial Services",
    "PNC": "Financial Services", "TFC": "Financial Services",
    "FITB": "Financial Services", "HBAN": "Financial Services",
    "RF": "Financial Services", "KEY": "Financial Services",
    "CFG": "Financial Services", "MTB": "Financial Services",
    "SIVB": "Financial Services", "ZION": "Financial Services",
    "HSBC": "Financial Services", "PYPL": "Financial Services",
    "SOFI": "Financial Services",

    # ── Consumer Cyclical ───────────────────────────────────────────────
    "AMZN": "Consumer Cyclical", "TSLA": "Consumer Cyclical",
    "HD": "Consumer Cyclical", "COST": "Consumer Cyclical",
    "MCD": "Consumer Cyclical", "NKE": "Consumer Cyclical",
    "LOW": "Consumer Cyclical", "SBUX": "Consumer Cyclical",
    "TJX": "Consumer Cyclical", "BKNG": "Consumer Cyclical",
    "MAR": "Consumer Cyclical", "HLT": "Consumer Cyclical",
    "ORLY": "Consumer Cyclical", "AZO": "Consumer Cyclical",
    "ROST": "Consumer Cyclical", "DHI": "Consumer Cyclical",
    "LEN": "Consumer Cyclical", "NVR": "Consumer Cyclical",
    "PHM": "Consumer Cyclical", "GRMN": "Consumer Cyclical",
    "DKNG": "Consumer Cyclical", "RCL": "Consumer Cyclical",
    "CCL": "Consumer Cyclical", "NCLH": "Consumer Cyclical",
    "GM": "Consumer Cyclical", "F": "Consumer Cyclical",
    "RIVN": "Consumer Cyclical", "LCID": "Consumer Cyclical",
    "CMG": "Consumer Cyclical", "YUM": "Consumer Cyclical",
    "DPZ": "Consumer Cyclical", "WYNN": "Consumer Cyclical",
    "LVS": "Consumer Cyclical", "MGM": "Consumer Cyclical",
    "EBAY": "Consumer Cyclical", "ETSY": "Consumer Cyclical",
    "W": "Consumer Cyclical", "BBY": "Consumer Cyclical",
    "DG": "Consumer Cyclical", "DLTR": "Consumer Cyclical",
    "POOL": "Consumer Cyclical", "LULU": "Consumer Cyclical",
    "ONON": "Consumer Cyclical", "RACE": "Consumer Cyclical",
    "MELI": "Consumer Cyclical", "SE": "Consumer Cyclical",
    "PDD": "Consumer Cyclical", "JD": "Consumer Cyclical",
    "BABA": "Consumer Cyclical", "TM": "Consumer Cyclical",
    "ABNB": "Consumer Cyclical", "DASH": "Consumer Cyclical",
    "CPRT": "Consumer Cyclical", "GPC": "Consumer Cyclical",
    "TSCO": "Consumer Cyclical", "ULTA": "Consumer Cyclical",
    "KMX": "Consumer Cyclical", "APTV": "Consumer Cyclical",
    "BWA": "Consumer Cyclical", "LEA": "Consumer Cyclical",
    "SKX": "Consumer Cyclical", "RL": "Consumer Cyclical",
    "TPR": "Consumer Cyclical", "DECK": "Consumer Cyclical",
    "BIRK": "Consumer Cyclical", "CROX": "Consumer Cyclical",

    # ── Communication Services ──────────────────────────────────────────
    "META": "Communication Services", "GOOGL": "Communication Services",
    "GOOG": "Communication Services", "NFLX": "Communication Services",
    "DIS": "Communication Services", "CMCSA": "Communication Services",
    "T": "Communication Services", "VZ": "Communication Services",
    "TMUS": "Communication Services", "CHTR": "Communication Services",
    "EA": "Communication Services", "TTWO": "Communication Services",
    "ATVI": "Communication Services", "MTCH": "Communication Services",
    "ZG": "Communication Services", "PINS": "Communication Services",
    "SNAP": "Communication Services", "ROKU": "Communication Services",
    "RBLX": "Communication Services", "SPOT": "Communication Services",
    "WBD": "Communication Services", "PARA": "Communication Services",
    "LYV": "Communication Services", "FOXA": "Communication Services",
    "FOX": "Communication Services", "IPG": "Communication Services",
    "OMC": "Communication Services",

    # ── Industrials ─────────────────────────────────────────────────────
    "CAT": "Industrials", "RTX": "Industrials", "HON": "Industrials",
    "UNP": "Industrials", "UPS": "Industrials", "BA": "Industrials",
    "DE": "Industrials", "LMT": "Industrials", "GE": "Industrials",
    "GEV": "Industrials", "ADP": "Industrials", "ETN": "Industrials",
    "ITW": "Industrials", "EMR": "Industrials", "NOC": "Industrials",
    "GD": "Industrials", "WM": "Industrials", "RSG": "Industrials",
    "CSX": "Industrials", "NSC": "Industrials", "FDX": "Industrials",
    "PCAR": "Industrials", "FAST": "Industrials", "VRSK": "Industrials",
    "CTAS": "Industrials", "PAYX": "Industrials", "ROK": "Industrials",
    "AME": "Industrials", "IR": "Industrials", "XYL": "Industrials",
    "CARR": "Industrials", "OTIS": "Industrials", "SWK": "Industrials",
    "PH": "Industrials", "DOV": "Industrials", "UBER": "Industrials",
    "LYFT": "Industrials", "CRS": "Industrials", "TT": "Industrials",
    "HWM": "Industrials", "AXON": "Industrials", "WAB": "Industrials",
    "CPAY": "Industrials", "LDOS": "Industrials", "J": "Industrials",
    "LHX": "Industrials", "TDG": "Industrials", "PWR": "Industrials",

    # ── Consumer Defensive ──────────────────────────────────────────────
    "PG": "Consumer Defensive", "KO": "Consumer Defensive",
    "PEP": "Consumer Defensive", "WMT": "Consumer Defensive",
    "PM": "Consumer Defensive", "MO": "Consumer Defensive",
    "MDLZ": "Consumer Defensive", "CL": "Consumer Defensive",
    "KMB": "Consumer Defensive", "GIS": "Consumer Defensive",
    "SJM": "Consumer Defensive", "K": "Consumer Defensive",
    "HSY": "Consumer Defensive", "KHC": "Consumer Defensive",
    "STZ": "Consumer Defensive", "BF.B": "Consumer Defensive",
    "TAP": "Consumer Defensive", "ADM": "Consumer Defensive",
    "SYY": "Consumer Defensive", "KR": "Consumer Defensive",
    "EL": "Consumer Defensive", "CHD": "Consumer Defensive",
    "CLX": "Consumer Defensive", "MNST": "Consumer Defensive",
    "TSN": "Consumer Defensive", "HRL": "Consumer Defensive",
    "CPB": "Consumer Defensive", "MKC": "Consumer Defensive",
    "CAG": "Consumer Defensive", "TGT": "Consumer Defensive",
    "SFM": "Consumer Defensive", "NESN": "Consumer Defensive",

    # ── Energy ──────────────────────────────────────────────────────────
    "XOM": "Energy", "CVX": "Energy", "COP": "Energy",
    "EOG": "Energy", "SLB": "Energy", "MPC": "Energy",
    "PSX": "Energy", "PXD": "Energy", "WMB": "Energy",
    "VLO": "Energy", "OKE": "Energy", "HAL": "Energy",
    "KMI": "Energy", "BKR": "Energy", "FANG": "Energy",
    "DVN": "Energy", "CTRA": "Energy", "HES": "Energy",
    "OXY": "Energy", "APA": "Energy", "EQT": "Energy",
    "SHEL": "Energy", "BP": "Energy", "TTE": "Energy",

    # ── Utilities ───────────────────────────────────────────────────────
    "NEE": "Utilities", "DUK": "Utilities", "SO": "Utilities",
    "D": "Utilities", "AEP": "Utilities", "SRE": "Utilities",
    "EXC": "Utilities", "XEL": "Utilities", "ED": "Utilities",
    "WEC": "Utilities", "ES": "Utilities", "AWK": "Utilities",
    "AEE": "Utilities", "DTE": "Utilities", "EIX": "Utilities",
    "PPL": "Utilities", "FE": "Utilities", "CMS": "Utilities",
    "ATO": "Utilities", "CNP": "Utilities", "NI": "Utilities",
    "EVRG": "Utilities", "PNW": "Utilities", "NRG": "Utilities",
    "CEG": "Utilities", "VST": "Utilities",

    # ── Real Estate ─────────────────────────────────────────────────────
    "PLD": "Real Estate", "AMT": "Real Estate", "EQIX": "Real Estate",
    "WELL": "Real Estate", "SPG": "Real Estate", "DLR": "Real Estate",
    "PSA": "Real Estate", "O": "Real Estate", "CCI": "Real Estate",
    "VICI": "Real Estate", "SBAC": "Real Estate", "AVB": "Real Estate",
    "EQR": "Real Estate", "ARE": "Real Estate", "MAA": "Real Estate",
    "UDR": "Real Estate", "ESS": "Real Estate", "CPT": "Real Estate",
    "INVH": "Real Estate", "KIM": "Real Estate", "REG": "Real Estate",
    "BXP": "Real Estate", "VTR": "Real Estate", "HST": "Real Estate",
    "IRM": "Real Estate",

    # ── Basic Materials ─────────────────────────────────────────────────
    "LIN": "Basic Materials", "APD": "Basic Materials",
    "SHW": "Basic Materials", "ECL": "Basic Materials",
    "NEM": "Basic Materials", "FCX": "Basic Materials",
    "DOW": "Basic Materials", "DD": "Basic Materials",
    "NUE": "Basic Materials", "STLD": "Basic Materials",
    "VMC": "Basic Materials", "MLM": "Basic Materials",
    "PPG": "Basic Materials", "ALB": "Basic Materials",
    "CF": "Basic Materials", "MOS": "Basic Materials",
    "IFF": "Basic Materials", "CE": "Basic Materials",
    "EMN": "Basic Materials", "IP": "Basic Materials",
    "PKG": "Basic Materials", "AVY": "Basic Materials",
    "BALL": "Basic Materials", "CTVA": "Basic Materials",
    "FMC": "Basic Materials",

    # ── Phase 7.48 (C4) Share-class secondaries + ADRs ─────────────────
    # These were resolving to "Unknown" because the parent ticker is in
    # the map but the share-class variant is a distinct symbol. Direct
    # entries are the fast path; the `_strip_share_class_suffix` helper
    # below catches future ones generically (e.g. random `XYZ.B`).
    "BRK.A": "Financial Services", "BRK.B": "Financial Services",
    "BF.A": "Consumer Defensive",  "BF.B": "Consumer Defensive",
    "LEN.B": "Consumer Cyclical",
    # Liberty Latin America class A/C (LILA / LILAK) — telecom infrastructure
    "LILA": "Communication Services", "LILAK": "Communication Services",
    # Liberty Live (LLYVK / LLYVA) — live entertainment / Formula One holdings
    "LLYVK": "Communication Services", "LLYVA": "Communication Services",
    # Liberty Media Formula One (FWONK / FWONA)
    "FWONK": "Communication Services", "FWONA": "Communication Services",
    # Atlanta Braves Holdings (BATRK / BATRA / BATRB)
    "BATRK": "Communication Services", "BATRA": "Communication Services",
    "BATRB": "Communication Services",
    # Heineken NV ADR (Consumer Defensive — beverages)
    "HEIA": "Consumer Defensive",
}


# ---------------------------------------------------------------------------
# Phase 7.48 (C4) — share-class fallback helper.
# When a ticker like XYZ.B isn't in SP500_GICS but XYZ is, treat them as
# the same business for sector classification. Lennar A and Lennar B
# differ only in voting rights, not in line of business.
# ---------------------------------------------------------------------------

def _strip_share_class_suffix(symbol: str) -> str | None:
    """Return the candidate primary ticker for a share-class secondary,
    or None when no transformation applies.

    Examples:
        LEN.B → LEN, BRK.B → BRK, BF.B → BF, RDS-A → RDS

    Note: this only generates a *candidate* — caller still has to look
    up that candidate in SP500_GICS / SECTOR_OVERRIDES to confirm the
    primary class is known.
    """
    sym = (symbol or "").upper().strip()
    if not sym:
        return None
    for sep in (".", "-"):
        if sep in sym:
            base = sym.split(sep, 1)[0]
            if base and base != sym and len(base) >= 2:
                return base
    return None

# ---------------------------------------------------------------------------
# Tier 3: FMP sector label normalization
# FMP uses labels that are *mostly* GICS-aligned, but some differ.
# This maps non-standard FMP labels → our canonical 11.
# ---------------------------------------------------------------------------
FMP_SECTOR_NORMALIZE: dict[str, str] = {
    # Exact matches (already canonical)
    "Technology": "Technology",
    "Healthcare": "Healthcare",
    "Financial Services": "Financial Services",
    "Consumer Cyclical": "Consumer Cyclical",
    "Communication Services": "Communication Services",
    "Industrials": "Industrials",
    "Consumer Defensive": "Consumer Defensive",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Real Estate": "Real Estate",
    "Basic Materials": "Basic Materials",
    # FMP variants / legacy labels
    "Finance": "Financial Services",
    "Financial": "Financial Services",
    "Financials": "Financial Services",
    "Health Care": "Healthcare",
    "Health care": "Healthcare",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Information Technology": "Technology",
    "Materials": "Basic Materials",
    "Telecommunication Services": "Communication Services",
    "Telecom": "Communication Services",
    "Telecommunications": "Communication Services",
    "Media": "Communication Services",
    "Entertainment": "Communication Services",
    "Industrial Goods": "Industrials",
    "Industrial": "Industrials",
    "Services": "Industrials",
    "Conglomerates": "Industrials",
    "Oil & Gas": "Energy",
    "Real estate": "Real Estate",
    "REIT": "Real Estate",
    # Non-GICS but valid for ETFs — pass through as-is
    "Fixed Income": "Fixed Income",
    "Broad Market": "Broad Market",
    "Commodities": "Commodities",
    "Alternatives": "Alternatives",
    "Multi-Asset": "Multi-Asset",
}


def normalize_sector(raw_sector: str | None) -> str:
    """
    Normalize a raw FMP sector label to one of the canonical 11 GICS sectors.
    Returns 'Unknown' if the label can't be mapped.
    """
    if not raw_sector:
        return "Unknown"
    s = raw_sector.strip()
    # Direct match
    if s in CANONICAL_SECTORS:
        return s
    # Normalization map (case-sensitive first, then case-insensitive)
    if s in FMP_SECTOR_NORMALIZE:
        return FMP_SECTOR_NORMALIZE[s]
    # Case-insensitive fallback
    s_lower = s.lower()
    for fmp_label, canonical in FMP_SECTOR_NORMALIZE.items():
        if fmp_label.lower() == s_lower:
            return canonical
    return "Unknown"


def apply_sector_override(
    symbol: str,
    sector: str | None = None,
    industry: str | None = None,
) -> tuple[str, str]:
    """
    Resolve the canonical GICS sector for a symbol.

    Priority:
      1. SECTOR_OVERRIDES (manual corrections) — highest priority
      2. SP500_GICS (static GICS map for ~600 symbols)
      3. normalize_sector(fmp_sector) — FMP label normalization
      4. 'Unknown' fallback

    Returns (sector, industry) — always strings, never None.
    """
    sym = (symbol or "").upper().strip()
    ind = industry or ""

    # Tier 1: Manual override (highest priority)
    override = SECTOR_OVERRIDES.get(sym)
    if override:
        return override["sector"], override.get("industry", ind)

    # Tier 2: Static GICS map
    gics = SP500_GICS.get(sym)
    if gics:
        return gics, ind

    # Tier 2b (Phase 7.48 C4): Share-class fallback.
    # If the symbol is an unknown share-class secondary (LEN.B, RDS-A,
    # etc.), try the primary class. Voting-rights variants share the
    # underlying business so they share the sector.
    primary = _strip_share_class_suffix(sym)
    if primary:
        primary_override = SECTOR_OVERRIDES.get(primary)
        if primary_override:
            return primary_override["sector"], primary_override.get("industry", ind)
        primary_gics = SP500_GICS.get(primary)
        if primary_gics:
            return primary_gics, ind

    # Tier 3: Normalize the FMP label
    normalized = normalize_sector(sector)
    return normalized, ind


def audit_sectors(symbols_with_sectors: list[tuple[str, str]]) -> list[dict]:
    """
    Audit a list of (symbol, current_sector) tuples against the GICS map.
    Returns list of mismatches: [{"symbol": ..., "current": ..., "expected": ..., "source": ...}]
    Useful for finding FMP misclassifications in the DB.
    """
    mismatches: list[dict] = []
    for sym, current in symbols_with_sectors:
        sym = sym.upper().strip()
        current = (current or "").strip()
        if not current or current == "Unknown":
            continue

        # Check override first
        override = SECTOR_OVERRIDES.get(sym)
        if override and override["sector"] != current:
            mismatches.append({
                "symbol": sym,
                "current": current,
                "expected": override["sector"],
                "source": "override",
            })
            continue

        # Check GICS map
        gics = SP500_GICS.get(sym)
        if gics and gics != current:
            # Also check if current is a valid normalization
            normalized = normalize_sector(current)
            if normalized != gics:
                mismatches.append({
                    "symbol": sym,
                    "current": current,
                    "expected": gics,
                    "source": "sp500_gics",
                })

    return mismatches
