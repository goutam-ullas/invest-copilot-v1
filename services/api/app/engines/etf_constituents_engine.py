# app/engines/etf_constituents_engine.py
"""ETF Constituents Engine — fetch full ETF holdings from FMP.

Replaces the static top-10 seed data with complete constituent lists
including weights, providing accurate sector decomposition and
concentration metrics for ETF-heavy portfolios.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ETF_CONSTITUENTS_REFRESH_ENABLED = os.getenv(
    "ETF_CONSTITUENTS_REFRESH_ENABLED", "1"
).lower() in ("1", "true", "yes")


def is_etf(symbol: str) -> bool:
    """Check if a symbol is a known ETF.

    Priority: 1) etf_reference table (fast, local)
              2) FMP profile isEtf field (fallback, auto-registers)
    """
    sym = symbol.upper()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT 1 FROM etf_reference WHERE UPPER(symbol) = :sym LIMIT 1"),
                {"sym": sym},
            ).fetchone()
        if row is not None:
            return True
    except Exception as e:
        log.warning("is_etf(%s) db check failed: %s", sym, e)
        return False

    # Fallback: check FMP profile and auto-register if ETF
    try:
        result = _check_and_register_etf_from_fmp(sym)
        return result
    except Exception as e:
        log.warning("is_etf(%s) FMP fallback failed: %s", sym, e)
        return False


def _check_and_register_etf_from_fmp(symbol: str) -> bool:
    """Check FMP profile for isEtf flag and auto-register if true."""
    try:
        from ..integrations.fmp import get_company_profile
        profile = get_company_profile(symbol)
        if not profile or not profile.get("isEtf"):
            return False

        # Auto-register in etf_reference
        eng = get_engine()
        with eng.connect() as conn:
            # Infer asset_class from sector/industry
            industry = str(profile.get("industry") or "").lower()
            sector = str(profile.get("sector") or "").lower()
            if any(kw in industry for kw in ("bond", "fixed income", "treasury", "municipal")):
                asset_class = "fixed_income"
            elif any(kw in industry for kw in ("money market", "cash", "t-bill")):
                asset_class = "cash"
            elif any(kw in industry for kw in ("commodity", "gold", "silver", "bitcoin", "crypto", "real estate")):
                asset_class = "alternatives"
            else:
                asset_class = "equity"

            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                conn.execute(text("""
                    INSERT OR IGNORE INTO etf_reference
                        (symbol, name, asset_class, sector, country, industry,
                         expense_ratio, dividend_yield, aum, price)
                    VALUES (:sym, :name, :ac, :sector, :country, :industry,
                            :er, :dy, :aum, :price)
                """), {
                    "sym": symbol.upper(),
                    "name": profile.get("companyName") or symbol.upper(),
                    "ac": asset_class,
                    "sector": profile.get("sector") or "",
                    "country": profile.get("country") or "United States",
                    "industry": profile.get("industry") or "",
                    "er": profile.get("expenseRatio"),
                    "dy": profile.get("lastDiv"),
                    "aum": profile.get("mktCap"),
                    "price": profile.get("price"),
                })
            else:
                conn.execute(text("""
                    INSERT INTO etf_reference
                        (symbol, name, asset_class, sector, country, industry,
                         expense_ratio, dividend_yield, aum, price)
                    VALUES (:sym, :name, :ac, :sector, :country, :industry,
                            :er, :dy, :aum, :price)
                    ON CONFLICT (symbol) DO NOTHING
                """), {
                    "sym": symbol.upper(),
                    "name": profile.get("companyName") or symbol.upper(),
                    "ac": asset_class,
                    "sector": profile.get("sector") or "",
                    "country": profile.get("country") or "United States",
                    "industry": profile.get("industry") or "",
                    "er": profile.get("expenseRatio"),
                    "dy": profile.get("lastDiv"),
                    "aum": profile.get("mktCap"),
                    "price": profile.get("price"),
                })
            conn.commit()
        log.info("Auto-registered ETF %s from FMP profile (asset_class=%s)", symbol, asset_class)
        return True
    except Exception as e:
        log.warning("_check_and_register_etf_from_fmp(%s) failed: %s", symbol, e)
        return False


def refresh_etf_constituents(symbol: str, region: str = "us") -> dict:
    """Fetch full ETF constituent holdings from FMP and persist to DB.

    Always returns {"ok": bool, ...}. Never raises.
    """
    if not ETF_CONSTITUENTS_REFRESH_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        from ..integrations.fmp import get_etf_holders
        from .symbol_priority import mark_refreshed

        holders = get_etf_holders(symbol)
        if not holders:
            return {"ok": True, "skipped": True, "reason": "not_etf_or_no_data"}

        eng = get_engine()
        now = datetime.now(timezone.utc).isoformat()
        count = 0

        with eng.connect() as conn:
            # Remove ALL existing rows for this ETF (seed + fmp) to avoid
            # UNIQUE constraint conflicts on (etf_symbol, constituent_symbol)
            conn.execute(
                text("DELETE FROM etf_constituents WHERE etf_symbol = :etf"),
                {"etf": symbol.upper()},
            )

            for h in holders:
                asset = (h.get("asset") or "").strip().upper()
                weight = h.get("weight")
                if not asset or weight is None:
                    continue
                # weight from FMP is already a percentage (e.g. 7.12 means 7.12%)
                weight_pct = float(weight)
                if weight_pct <= 0:
                    continue

                conn.execute(
                    text(
                        "INSERT INTO etf_constituents "
                        "(etf_symbol, constituent_symbol, weight_pct, source, fetched_at) "
                        "VALUES (:etf, :sym, :wt, 'fmp', :ts)"
                    ),
                    {
                        "etf": symbol.upper(),
                        "sym": asset,
                        "wt": weight_pct,
                        "ts": now,
                    },
                )
                count += 1

            conn.commit()

        mark_refreshed(symbol, "etf_constituents", region)
        log.info(
            "refresh_etf_constituents(%s): inserted %d constituents from FMP",
            symbol, count,
        )
        return {"ok": True, "count": count}

    except Exception as e:
        log.exception("refresh_etf_constituents(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}


def fetch_etf_holdings(symbol: str) -> list[dict] | None:
    """Fetch ETF holdings from DB. Returns list of {symbol, weight_pct} or None.

    Prefers FMP-sourced data. Falls back to seed data. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Prefer FMP data first
            rows = conn.execute(
                text(
                    "SELECT constituent_symbol AS symbol, weight_pct "
                    "FROM etf_constituents "
                    "WHERE etf_symbol = :etf AND source = 'fmp' "
                    "ORDER BY weight_pct DESC NULLS LAST"
                ),
                {"etf": symbol.upper()},
            ).mappings().all()

            if not rows:
                # Fall back to any source (including seed)
                rows = conn.execute(
                    text(
                        "SELECT constituent_symbol AS symbol, weight_pct "
                        "FROM etf_constituents "
                        "WHERE etf_symbol = :etf "
                        "ORDER BY weight_pct DESC NULLS LAST"
                    ),
                    {"etf": symbol.upper()},
                ).mappings().all()

        return [dict(r) for r in rows] if rows else None
    except Exception as e:
        log.warning("fetch_etf_holdings(%s) failed: %s", symbol, e)
        return None
