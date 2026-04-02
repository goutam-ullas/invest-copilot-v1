"""
Portfolio Overlap / Look-Through Detection Engine.

Identifies hidden concentration, pairwise ETF overlap, and true effective
exposure by looking through ETF wrappers to their underlying constituents.
"""
from __future__ import annotations

import logging
import os
from collections import defaultdict

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PORTFOLIO_OVERLAP_ENABLED = os.getenv("PORTFOLIO_OVERLAP_ENABLED", "1").lower() in ("1", "true", "yes")

# Thresholds
_HIDDEN_CONCENTRATION_PCT = 5.0   # flag if effective weight > 5%
_PAIRWISE_OVERLAP_MIN_PCT = 10.0  # only report pairwise overlap above this


# ---------------------------------------------------------------------------
# Static sector map for known ETF constituents (fallback when screen_results
# is empty, e.g. fresh demo portfolio import).  Covers the ~80 symbols in
# seed_common_etf_data() so look-through works immediately.
# ---------------------------------------------------------------------------

_CONSTITUENT_SECTORS: dict[str, str] = {
    # Mega-cap Tech
    "AAPL": "Technology", "MSFT": "Technology", "NVDA": "Technology",
    "AVGO": "Technology", "CRM": "Technology", "ADBE": "Technology",
    "CSCO": "Technology", "ACN": "Technology", "AMD": "Technology",
    "ORCL": "Technology", "TXN": "Technology", "MU": "Technology",
    # Consumer Cyclical
    "AMZN": "Consumer Cyclical", "TSLA": "Consumer Cyclical",
    "HD": "Consumer Cyclical", "COST": "Consumer Cyclical",
    # Communication Services
    "META": "Communication Services", "GOOGL": "Communication Services",
    "GOOG": "Communication Services",
    # Financial Services
    "BRK.B": "Financial Services", "JPM": "Financial Services",
    "V": "Financial Services", "MA": "Financial Services",
    "BAC": "Financial Services", "WFC": "Financial Services",
    "GS": "Financial Services", "SPGI": "Financial Services",
    "MS": "Financial Services", "AXP": "Financial Services",
    # Healthcare
    "LLY": "Healthcare", "UNH": "Healthcare", "JNJ": "Healthcare",
    "ABBV": "Healthcare", "MRK": "Healthcare", "TMO": "Healthcare",
    "ABT": "Healthcare", "PFE": "Healthcare", "AMGN": "Healthcare",
    "DHR": "Healthcare", "BMY": "Healthcare",
    # Consumer Defensive
    "PG": "Consumer Defensive", "KO": "Consumer Defensive",
    "PEP": "Consumer Defensive",
    # Energy
    "XOM": "Energy", "CVX": "Energy", "COP": "Energy",
    "EOG": "Energy", "SLB": "Energy", "MPC": "Energy",
    "PSX": "Energy", "PXD": "Energy", "WMB": "Energy", "VLO": "Energy",
    # Industrials
    "CAT": "Industrials", "LMT": "Industrials",
    # Communication / Telecom
    "VZ": "Communication Services",
    # Real Estate
    "PLD": "Real Estate", "AMT": "Real Estate", "EQIX": "Real Estate",
    "WELL": "Real Estate", "SPG": "Real Estate", "DLR": "Real Estate",
    "PSA": "Real Estate", "O": "Real Estate", "CCI": "Real Estate",
    "VICI": "Real Estate",
    # Small cap / speculative (IWM constituents)
    "SMCI": "Technology", "MSTR": "Technology", "SFM": "Consumer Defensive",
    "FNF": "Financial Services", "CARG": "Technology",
    "INSM": "Healthcare", "RVMD": "Healthcare",
    "CRS": "Industrials", "EHC": "Healthcare", "SKX": "Consumer Cyclical",
    # International (common ADRs / tickers)
    "TSM": "Technology", "ASML": "Technology", "SAP": "Technology",
    "AZN": "Healthcare", "TM": "Consumer Cyclical",
    "HSBC": "Financial Services",
    "NOVO-B": "Healthcare", "NOVN": "Healthcare",
    "NESN": "Consumer Defensive", "SHEL": "Energy",
    # ARK Innovation
    "COIN": "Financial Services", "ROKU": "Communication Services",
    "SQ": "Financial Services", "PATH": "Technology",
    "RBLX": "Communication Services", "SHOP": "Technology",
    "TWLO": "Technology", "ZM": "Technology", "CRSP": "Healthcare",
    # Common holdings often misclassified by FMP (GICS-corrected)
    "UBER": "Industrials", "LYFT": "Industrials",
    "ABNB": "Consumer Cyclical", "DASH": "Consumer Cyclical",
    "MELI": "Consumer Cyclical", "RACE": "Consumer Cyclical",
    "LULU": "Consumer Cyclical", "ONON": "Consumer Cyclical",
    "NVO": "Healthcare", "SPOT": "Communication Services",
    "NFLX": "Communication Services", "DIS": "Communication Services",
}


def _normalize_symbol(sym: str) -> str:
    """Normalize BRK-B → BRK.B style for consistent lookups."""
    return sym.replace("-", ".")


# ---------------------------------------------------------------------------
# ETF constituent data
# ---------------------------------------------------------------------------

def fetch_etf_constituents(etf_symbol: str) -> list[dict]:
    """
    Look up ETF holdings from the etf_constituents table.
    Prefers FMP-sourced data; triggers on-demand fetch if no data exists.
    Falls back to seed data and static _COMMON_ETF_DATA as last resort.
    Returns list of {symbol, weight_pct}. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT constituent_symbol AS symbol, weight_pct
                FROM etf_constituents
                WHERE etf_symbol = :etf
                ORDER BY weight_pct DESC NULLS LAST
            """), {"etf": etf_symbol.upper()}).mappings().all()

        if rows:
            return [dict(r) for r in rows]

        # No rows in DB — try on-demand FMP fetch for known ETFs
        try:
            from .etf_constituents_engine import refresh_etf_constituents, is_etf
            if is_etf(etf_symbol):
                result = refresh_etf_constituents(etf_symbol)
                if result.get("ok") and result.get("count", 0) > 0:
                    # Re-query after successful fetch
                    with eng.connect() as conn:
                        rows = conn.execute(text("""
                            SELECT constituent_symbol AS symbol, weight_pct
                            FROM etf_constituents
                            WHERE etf_symbol = :etf
                            ORDER BY weight_pct DESC NULLS LAST
                        """), {"etf": etf_symbol.upper()}).mappings().all()
                    if rows:
                        return [dict(r) for r in rows]
        except Exception as e:
            log.warning("on-demand ETF fetch for %s failed: %s", etf_symbol, e)

        # Final fallback — static seed data
        seed = _COMMON_ETF_DATA.get(etf_symbol.upper(), [])
        if seed:
            return [{"symbol": s, "weight_pct": w} for s, w in seed]

        return []
    except Exception as e:
        log.warning("fetch_etf_constituents(%s) failed: %s", etf_symbol, e)
        return []


def resolve_etf_sector_weights(
    etf_symbol: str,
    sector_lookup: dict[str, str],
    fallback_sector: str = "Unknown",
) -> dict[str, float]:
    """
    Decompose an ETF into sector weights using constituent data.

    Uses the etf_constituents table for holdings, then looks up each
    constituent's sector from the provided sector_lookup dict (built from
    screen_results).  Normalizes weights so they sum to 1.0 (compensates
    for only having top-10 data which covers ~30-50% of each ETF).

    Returns dict mapping sector name to fraction (0.0-1.0).
    Falls back to {fallback_sector: 1.0} when no usable data.
    """
    constituents = fetch_etf_constituents(etf_symbol)
    if not constituents:
        return {fallback_sector: 1.0}

    sector_weights: dict[str, float] = {}
    total_weight = 0.0

    for c in constituents:
        sym = str(c.get("symbol") or "").upper().strip()
        wt = float(c.get("weight_pct") or 0)
        if not sym or wt <= 0 or sym.startswith("_"):
            continue
        # Try screen_results lookup (both raw and normalized), then static fallback
        norm = _normalize_symbol(sym)
        sector = (
            sector_lookup.get(sym)
            or sector_lookup.get(norm)
            or _CONSTITUENT_SECTORS.get(sym)
            or _CONSTITUENT_SECTORS.get(norm)
            or "Unknown"
        )
        sector_weights[sector] = sector_weights.get(sector, 0.0) + wt
        total_weight += wt

    if total_weight <= 0:
        return {fallback_sector: 1.0}

    # Normalize to sum to 1.0 (proportional redistribution)
    return {s: w / total_weight for s, w in sector_weights.items()}


def _get_common_etf_data() -> dict[str, list[tuple[str, float]]]:
    """Return approximate top-10 holdings for common ETFs (no DB access needed)."""
    return _COMMON_ETF_DATA


# Approximate top-10 holdings as of early 2026 (directionally correct for MVP)
_COMMON_ETF_DATA: dict[str, list[tuple[str, float]]] = {
        # --- S&P 500 trackers ---
        "VOO": [
            ("AAPL", 7.0), ("MSFT", 6.5), ("NVDA", 6.0), ("AMZN", 3.8),
            ("META", 2.5), ("GOOGL", 2.1), ("GOOG", 1.8), ("BRK.B", 1.7),
            ("LLY", 1.5), ("AVGO", 1.5),
        ],
        "SPY": [
            ("AAPL", 7.0), ("MSFT", 6.5), ("NVDA", 6.0), ("AMZN", 3.8),
            ("META", 2.5), ("GOOGL", 2.1), ("GOOG", 1.8), ("BRK.B", 1.7),
            ("LLY", 1.5), ("AVGO", 1.5),
        ],
        "IVV": [
            ("AAPL", 7.0), ("MSFT", 6.5), ("NVDA", 6.0), ("AMZN", 3.8),
            ("META", 2.5), ("GOOGL", 2.1), ("GOOG", 1.8), ("BRK.B", 1.7),
            ("LLY", 1.5), ("AVGO", 1.5),
        ],
        # --- Total US market ---
        "VTI": [
            ("AAPL", 6.3), ("MSFT", 5.8), ("NVDA", 5.2), ("AMZN", 3.4),
            ("META", 2.2), ("GOOGL", 1.9), ("GOOG", 1.6), ("BRK.B", 1.5),
            ("LLY", 1.3), ("AVGO", 1.3),
        ],
        "SCHB": [
            ("AAPL", 6.2), ("MSFT", 5.7), ("NVDA", 5.1), ("AMZN", 3.3),
            ("META", 2.2), ("GOOGL", 1.9), ("GOOG", 1.6), ("BRK.B", 1.5),
            ("LLY", 1.3), ("AVGO", 1.3),
        ],
        "SCHX": [
            ("AAPL", 6.8), ("MSFT", 6.3), ("NVDA", 5.8), ("AMZN", 3.7),
            ("META", 2.4), ("GOOGL", 2.0), ("GOOG", 1.7), ("BRK.B", 1.6),
            ("LLY", 1.4), ("AVGO", 1.4),
        ],
        # --- Nasdaq / Growth ---
        "QQQ": [
            ("AAPL", 8.8), ("MSFT", 8.1), ("NVDA", 7.5), ("AMZN", 5.3),
            ("META", 4.8), ("AVGO", 4.2), ("GOOGL", 2.7), ("GOOG", 2.5),
            ("COST", 2.6), ("TSLA", 2.4),
        ],
        "VUG": [
            ("AAPL", 12.5), ("MSFT", 11.5), ("NVDA", 10.0), ("AMZN", 6.5),
            ("META", 4.5), ("GOOGL", 3.0), ("GOOG", 2.5), ("AVGO", 2.5),
            ("TSLA", 2.0), ("LLY", 2.0),
        ],
        "IWF": [
            ("AAPL", 11.0), ("MSFT", 10.0), ("NVDA", 9.0), ("AMZN", 6.0),
            ("META", 4.0), ("GOOGL", 2.8), ("GOOG", 2.3), ("AVGO", 2.2),
            ("TSLA", 2.0), ("LLY", 1.8),
        ],
        "VOOG": [
            ("AAPL", 13.0), ("MSFT", 12.0), ("NVDA", 10.5), ("AMZN", 6.8),
            ("META", 4.6), ("GOOGL", 3.1), ("GOOG", 2.6), ("AVGO", 2.5),
            ("TSLA", 2.1), ("LLY", 1.9),
        ],
        # --- Value ---
        "VTV": [
            ("BRK.B", 3.5), ("JPM", 3.0), ("UNH", 2.8), ("XOM", 2.5),
            ("JNJ", 2.3), ("PG", 2.2), ("HD", 2.0), ("ABBV", 1.8),
            ("CVX", 1.7), ("MRK", 1.6),
        ],
        "IWD": [
            ("BRK.B", 3.2), ("JPM", 2.8), ("UNH", 2.5), ("XOM", 2.3),
            ("JNJ", 2.1), ("PG", 2.0), ("HD", 1.8), ("ABBV", 1.6),
            ("CVX", 1.5), ("MRK", 1.4),
        ],
        "VOOV": [
            ("BRK.B", 3.6), ("JPM", 3.1), ("UNH", 2.9), ("XOM", 2.6),
            ("JNJ", 2.4), ("PG", 2.3), ("HD", 2.1), ("ABBV", 1.9),
            ("CVX", 1.8), ("MRK", 1.7),
        ],
        # --- Dividend / Income ---
        "SCHD": [
            ("ABBV", 4.5), ("AMGN", 4.2), ("CSCO", 4.0), ("HD", 4.0),
            ("KO", 3.8), ("PEP", 3.5), ("TXN", 3.5), ("VZ", 3.3),
            ("PFE", 3.0), ("BMY", 2.8),
        ],
        "JEPI": [
            ("AAPL", 1.7), ("MSFT", 1.6), ("AMZN", 1.5), ("META", 1.4),
            ("NVDA", 1.3), ("GOOGL", 1.2), ("JPM", 1.1), ("V", 1.0),
            ("UNH", 0.9), ("PG", 0.8),
        ],
        "VIG": [
            ("AAPL", 4.5), ("MSFT", 4.0), ("JPM", 3.0), ("UNH", 2.8),
            ("JNJ", 2.5), ("PG", 2.3), ("HD", 2.2), ("MA", 2.0),
            ("V", 1.9), ("ABBV", 1.8),
        ],
        # --- Small Cap ---
        "IWM": [
            ("SMCI", 0.7), ("MSTR", 0.6), ("SFM", 0.5), ("FNF", 0.4),
            ("CARG", 0.4), ("INSM", 0.4), ("RVMD", 0.4), ("CRS", 0.3),
            ("EHC", 0.3), ("SKX", 0.3),
        ],
        # --- International ---
        "VT": [
            ("AAPL", 4.2), ("MSFT", 3.9), ("NVDA", 3.5), ("AMZN", 2.2),
            ("META", 1.5), ("GOOGL", 1.2), ("GOOG", 1.0), ("TSM", 0.9),
            ("BRK.B", 0.9), ("AVGO", 0.9),
        ],
        "VXUS": [
            ("TSM", 2.0), ("NOVO-B", 1.5), ("ASML", 1.3), ("SAP", 1.1),
            ("NESN", 1.0), ("AZN", 0.9), ("SHEL", 0.9), ("NOVN", 0.8),
            ("TM", 0.7), ("HSBC", 0.7),
        ],
        "VEA": [
            ("NOVO-B", 1.8), ("ASML", 1.5), ("SAP", 1.3), ("NESN", 1.2),
            ("AZN", 1.1), ("SHEL", 1.0), ("NOVN", 1.0), ("TM", 0.8),
            ("HSBC", 0.8), ("ROG", 0.7),
        ],
        "VWO": [
            ("TSM", 7.5), ("TCEHY", 4.0), ("BABA", 2.5), ("RELIANCE", 1.5),
            ("PDD", 1.4), ("INFY", 1.0), ("005930", 0.9), ("VALE", 0.8),
            ("JD", 0.7), ("NU", 0.7),
        ],
        # --- Sector ETFs ---
        "VGT": [
            ("AAPL", 16.5), ("MSFT", 15.0), ("NVDA", 13.0), ("AVGO", 5.0),
            ("CRM", 2.5), ("ADBE", 2.2), ("CSCO", 2.0), ("ACN", 2.0),
            ("AMD", 1.8), ("ORCL", 1.8),
        ],
        "XLK": [
            ("AAPL", 15.0), ("MSFT", 14.0), ("NVDA", 12.0), ("AVGO", 5.0),
            ("CRM", 2.5), ("ADBE", 2.2), ("CSCO", 2.0), ("ACN", 2.0),
            ("AMD", 1.8), ("ORCL", 1.8),
        ],
        "XLF": [
            ("BRK.B", 13.0), ("JPM", 10.0), ("V", 8.0), ("MA", 7.0),
            ("BAC", 4.5), ("WFC", 3.5), ("GS", 3.0), ("SPGI", 2.8),
            ("MS", 2.5), ("AXP", 2.3),
        ],
        "XLE": [
            ("XOM", 22.0), ("CVX", 16.0), ("COP", 5.5), ("EOG", 4.5),
            ("SLB", 4.0), ("MPC", 4.0), ("PSX", 3.5), ("PXD", 3.0),
            ("WMB", 3.0), ("VLO", 2.5),
        ],
        "XLV": [
            ("LLY", 11.0), ("UNH", 9.5), ("JNJ", 7.0), ("ABBV", 6.0),
            ("MRK", 5.5), ("TMO", 4.0), ("ABT", 3.5), ("PFE", 3.0),
            ("AMGN", 3.0), ("DHR", 2.5),
        ],
        # --- ARK Innovation ---
        "ARKK": [
            ("TSLA", 10.0), ("COIN", 8.0), ("ROKU", 7.5), ("SQ", 6.5),
            ("PATH", 5.0), ("RBLX", 4.5), ("SHOP", 4.0), ("TWLO", 3.5),
            ("ZM", 3.5), ("CRSP", 3.0),
        ],
        # --- Real Estate ---
        "VNQ": [
            ("PLD", 8.5), ("AMT", 7.0), ("EQIX", 5.5), ("WELL", 4.5),
            ("SPG", 4.0), ("DLR", 3.5), ("PSA", 3.5), ("O", 3.0),
            ("CCI", 3.0), ("VICI", 2.5),
        ],
        # --- Bond ETFs (no equity constituents to look through) ---
        # Insert a sentinel row so these are recognized as known ETFs
        # but will yield an empty constituent list for equity look-through.
    "BND": [("_BOND_FUND", 0.0)],
    "AGG": [("_BOND_FUND", 0.0)],
    "TLT": [("_BOND_FUND", 0.0)],
}


def seed_common_etf_data(conn) -> int:
    """
    Seed top ~30 US ETFs with approximate top-10 constituent weights.
    Uses INSERT OR IGNORE / ON CONFLICT DO NOTHING pattern.
    Returns the number of rows inserted.
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    etf_data = _COMMON_ETF_DATA

    count = 0
    for etf, holdings in etf_data.items():
        for constituent, weight in holdings:
            if is_sqlite:
                conn.execute(text(
                    "INSERT OR IGNORE INTO etf_constituents "
                    "(etf_symbol, constituent_symbol, weight_pct) "
                    "VALUES (:etf, :sym, :wt)"
                ), {"etf": etf, "sym": constituent, "wt": weight})
            else:
                conn.execute(text(
                    "INSERT INTO etf_constituents "
                    "(etf_symbol, constituent_symbol, weight_pct) "
                    "VALUES (:etf, :sym, :wt) "
                    "ON CONFLICT (etf_symbol, constituent_symbol) DO NOTHING"
                ), {"etf": etf, "sym": constituent, "wt": weight})
            count += 1

    return count


# ---------------------------------------------------------------------------
# Portfolio loading helpers
# ---------------------------------------------------------------------------

def _load_positions(user_id: str, account_id: str | None = None) -> list[dict]:
    """Load portfolio positions with market values. Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            acct_filter = "AND account_id = :acct" if account_id else ""
            params: dict = {"uid": user_id}
            if account_id:
                params["acct"] = account_id

            rows = conn.execute(text(f"""
                SELECT symbol, qty, mkt_value, mkt_price
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND COALESCE(qty, 0) <> 0
                  {acct_filter}
                ORDER BY COALESCE(mkt_value, 0) DESC
            """), params).mappings().all()

        positions = []
        for r in rows:
            d = dict(r)
            mv = _safe_float(d.get("mkt_value"))
            if mv <= 0:
                qty = _safe_float(d.get("qty"))
                price = _safe_float(d.get("mkt_price"))
                if qty > 0 and price > 0:
                    d["mkt_value"] = round(qty * price, 2)
            positions.append(d)

        return positions
    except Exception as e:
        log.warning("_load_positions failed: %s", e)
        return []


def _safe_float(v, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        f = float(v)
        return f if f == f else default
    except (ValueError, TypeError):
        return default


# ---------------------------------------------------------------------------
# Known ETF symbols (for identifying which positions are ETFs)
# ---------------------------------------------------------------------------

def _get_known_etf_symbols(conn) -> set[str]:
    """Return the set of ETF symbols we have constituent data for."""
    try:
        rows = conn.execute(text(
            "SELECT DISTINCT etf_symbol FROM etf_constituents"
        )).all()
        return {str(r[0]).upper() for r in rows}
    except Exception:
        return set()


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

def compute_portfolio_overlap(
    user_id: str,
    account_id: str | None = None,
) -> dict:
    """
    Compute portfolio overlap / look-through analysis.

    1. Loads user positions
    2. For ETF positions, looks up constituent weights
    3. Calculates effective exposure per underlying stock
    4. Identifies pairwise overlap, hidden concentration, true top 10

    Returns {"ok": True, "overlap": {...}}. Never raises.
    """
    if not PORTFOLIO_OVERLAP_ENABLED:
        return {"ok": True, "overlap": None, "reason": "feature_disabled"}

    uid = (user_id or "").strip()
    if not uid:
        return {"ok": True, "overlap": None, "reason": "no_user_id"}

    try:
        positions = _load_positions(uid, account_id)
        if not positions:
            return {"ok": True, "overlap": None, "reason": "no_positions"}

        # Compute total portfolio value
        total_value = sum(_safe_float(p.get("mkt_value")) for p in positions)
        if total_value <= 0:
            return {"ok": True, "overlap": None, "reason": "zero_portfolio_value"}

        eng = get_engine()
        with eng.connect() as conn:
            known_etfs = _get_known_etf_symbols(conn)

            # Classify positions as ETF or direct
            etf_positions: list[dict] = []
            direct_positions: list[dict] = []
            opaque_positions: list[str] = []

            for p in positions:
                sym = str(p.get("symbol") or "").upper().strip()
                if not sym:
                    continue
                mv = _safe_float(p.get("mkt_value"))
                weight_pct = (mv / total_value) * 100.0 if total_value > 0 else 0.0

                if sym in known_etfs:
                    # Load constituents (filter out sentinel rows)
                    const_rows = conn.execute(text("""
                        SELECT constituent_symbol, weight_pct
                        FROM etf_constituents
                        WHERE etf_symbol = :etf
                          AND constituent_symbol NOT LIKE '\\_%' ESCAPE '\\'
                          AND weight_pct > 0
                        ORDER BY weight_pct DESC NULLS LAST
                    """), {"etf": sym}).mappings().all()
                    constituents = [dict(r) for r in const_rows]

                    if constituents:
                        etf_positions.append({
                            "symbol": sym,
                            "weight_pct": weight_pct,
                            "constituents": constituents,
                        })
                    else:
                        # ETF with no equity constituent data (e.g., bond ETFs)
                        opaque_positions.append(sym)
                else:
                    # Check if it might be a fund/ETF we don't have data for
                    # Heuristic: symbols that are all uppercase and 2-5 chars
                    # could be ETFs we don't know about — but we treat them as
                    # direct stock holdings unless we have constituent data
                    direct_positions.append({
                        "symbol": sym,
                        "weight_pct": weight_pct,
                    })

        # --- Compute effective exposure ---
        # effective_exposure[stock_symbol] = {total: float, sources: [{fund, contribution_pct}]}
        effective_exposure: dict[str, dict] = defaultdict(
            lambda: {"total": 0.0, "sources": []}
        )

        # Direct holdings contribute their full weight
        for dp in direct_positions:
            sym = dp["symbol"]
            w = dp["weight_pct"]
            effective_exposure[sym]["total"] += w
            effective_exposure[sym]["sources"].append({
                "fund": "direct",
                "contribution_pct": round(w, 2),
            })

        # ETF holdings contribute (position_weight * constituent_weight / 100)
        for ep in etf_positions:
            etf_sym = ep["symbol"]
            etf_weight = ep["weight_pct"]
            for c in ep["constituents"]:
                csym = str(c.get("constituent_symbol") or "").upper().strip()
                cwt = _safe_float(c.get("weight_pct"))
                if csym and cwt > 0:
                    contribution = etf_weight * cwt / 100.0
                    effective_exposure[csym]["total"] += contribution
                    effective_exposure[csym]["sources"].append({
                        "fund": etf_sym,
                        "contribution_pct": round(contribution, 2),
                    })

        # --- Pairwise overlap ---
        pairwise = _compute_pairwise_overlap(etf_positions)

        # --- Hidden concentration (>5% effective weight from multiple sources) ---
        hidden_concentration = []
        for sym, data in effective_exposure.items():
            if data["total"] >= _HIDDEN_CONCENTRATION_PCT and len(data["sources"]) > 1:
                hidden_concentration.append({
                    "symbol": sym,
                    "effective_weight_pct": round(data["total"], 1),
                    "sources": sorted(
                        data["sources"],
                        key=lambda s: s["contribution_pct"],
                        reverse=True,
                    ),
                })
        hidden_concentration.sort(
            key=lambda x: x["effective_weight_pct"], reverse=True
        )

        # --- True top 10 ---
        all_exposures = [
            {"symbol": sym, "effective_weight_pct": round(data["total"], 1)}
            for sym, data in effective_exposure.items()
            if data["total"] > 0
        ]
        all_exposures.sort(key=lambda x: x["effective_weight_pct"], reverse=True)
        true_top_10 = all_exposures[:10]

        # --- Look-through coverage ---
        etf_value = sum(
            _safe_float(p.get("mkt_value"))
            for p in positions
            if str(p.get("symbol") or "").upper().strip() in known_etfs
            and str(p.get("symbol") or "").upper().strip() not in opaque_positions
        )
        direct_value = sum(
            _safe_float(p.get("mkt_value"))
            for p in positions
            if str(p.get("symbol") or "").upper().strip() not in known_etfs
        )
        look_through_value = etf_value + direct_value
        look_through_coverage_pct = round(
            look_through_value / total_value * 100.0, 1
        ) if total_value > 0 else 0.0

        overlap = {
            "pairwise": pairwise,
            "hidden_concentration": hidden_concentration,
            "true_top_10": true_top_10,
            "look_through_coverage_pct": look_through_coverage_pct,
            "opaque_positions": opaque_positions,
        }

        return {"ok": True, "overlap": overlap}

    except Exception as e:
        log.exception("compute_portfolio_overlap failed: %s", e)
        return {"ok": False, "error": str(e)}


def _compute_pairwise_overlap(etf_positions: list[dict]) -> list[dict]:
    """
    For any two ETFs the user holds, compute the overlap percentage.
    Overlap = sum of min(weight_a, weight_b) for shared constituents,
    normalized by the max of total constituent weights in either fund.
    """
    pairwise = []

    for i in range(len(etf_positions)):
        for j in range(i + 1, len(etf_positions)):
            a = etf_positions[i]
            b = etf_positions[j]

            # Build constituent weight maps
            a_map: dict[str, float] = {}
            for c in a["constituents"]:
                sym = str(c.get("constituent_symbol") or "").upper().strip()
                a_map[sym] = _safe_float(c.get("weight_pct"))

            b_map: dict[str, float] = {}
            for c in b["constituents"]:
                sym = str(c.get("constituent_symbol") or "").upper().strip()
                b_map[sym] = _safe_float(c.get("weight_pct"))

            shared = set(a_map.keys()) & set(b_map.keys())
            if not shared:
                continue

            overlap_weight = sum(min(a_map[s], b_map[s]) for s in shared)
            # Normalize: what fraction of each fund overlaps
            total_a = sum(a_map.values())
            total_b = sum(b_map.values())
            denom = min(total_a, total_b) if min(total_a, total_b) > 0 else 1.0
            overlap_pct = round(overlap_weight / denom * 100.0, 1)

            if overlap_pct >= _PAIRWISE_OVERLAP_MIN_PCT:
                pairwise.append({
                    "fund_a": a["symbol"],
                    "fund_b": b["symbol"],
                    "overlap_pct": overlap_pct,
                    "shared_holdings": len(shared),
                })

    pairwise.sort(key=lambda x: x["overlap_pct"], reverse=True)
    return pairwise
