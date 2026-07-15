# app/evals/research_config.py
"""Frozen research universe + quarterly anchor grid for memorization-free backtests.

The universe is 178 liquid US names (verified 2026-07-15) with full point-in-time
coverage: prices through 2026-07, company_profiles.sector, and a company_facts
revenue series filed <= 2024-01 (so pit_fundamentals resolves at every anchor).
Frozen (not queried live) for reproducibility. ~6x the original SOTA-30 → the
statistical power upgrade (per-sector n rises from ~2-3 to ~10-16).

Anchors are quarter-starts. Unresolved cells (anchor + horizon > latest price)
self-drop via pit_context, so the full grid is safe to pass at any horizon.
"""
from __future__ import annotations

EXPANDED_UNIVERSE = (
    "AA", "AAPL", "ABBV", "ABNB", "ABT", "ACN", "ADBE", "ADI", "ALB", "ALGN",
    "ALLE", "ALLY", "AMAT", "AMD", "AMGN", "AMT", "AMZN", "AON", "APD", "APP",
    "APTV", "ARM", "AVGO", "AXP", "BA", "BABA", "BAC", "BATRK", "BKNG", "BMY",
    "BRK-B", "BSX", "BWXT", "CAT", "CB", "CDNS", "CEG", "CF", "CHTR", "CI",
    "CLF", "CME", "COF", "COP", "COST", "CRM", "CSCO", "CSX", "CTSH", "CVS",
    "CVX", "DAL", "DASH", "DDOG", "DE", "DHR", "DIS", "DPZ", "DVA", "DVN",
    "DXCM", "ECL", "ELV", "EMR", "ENPH", "ENVX", "EOG", "ETN", "FCX", "FRSH",
    "FSLR", "FTNT", "FWONK", "GCT", "GE", "GILD", "GOOG", "GOOGL", "HAL", "HD",
    "HLT", "HON", "IBM", "INTC", "INTU", "ISRG", "JEF", "JNJ", "JPM", "KHC",
    "KMB", "KO", "KR", "LAMR", "LCID", "LEN", "LEU", "LI", "LLY", "LMT",
    "LOW", "LPX", "LULU", "MA", "MAR", "MCD", "MCO", "MDLZ", "MDT", "MELI",
    "META", "MMM", "MNST", "MO", "MOS", "MP", "MRK", "MRNA", "MSFT", "MU",
    "NEM", "NET", "NFLX", "NKE", "NOW", "NUE", "NVDA", "NVR", "NYT", "O",
    "OKTA", "ORCL", "OXY", "PANW", "PEP", "PFE", "PG", "PLTR", "PNC", "POOL",
    "PRCT", "PSA", "QCOM", "RBLX", "RTX", "RUN", "SBUX", "SCHW", "SE", "SHOP",
    "SHW", "SIRI", "SLB", "SMR", "SNOW", "SO", "SONO", "SPGI", "STZ", "SYK",
    "T", "TJX", "TMUS", "TOST", "TSLA", "TXN", "UBER", "UNH", "UNP", "UPS",
    "USB", "V", "VEEV", "VRSN", "VRTX", "VZ", "WMT", "XOM",
)

# Quarter-start anchors. 365d resolves for anchors <= ~2025-07; shorter horizons
# extend later (2025-10 -> 270d, 2026-01 -> 180d, 2026-04 -> 90d).
QUARTERLY_ANCHORS = (
    "2024-01-02", "2024-04-01", "2024-07-01", "2024-10-01",
    "2025-01-02", "2025-04-01", "2025-07-01",
    "2025-10-01", "2026-01-02", "2026-04-01",
)
