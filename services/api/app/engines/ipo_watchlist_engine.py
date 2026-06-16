"""IPO Watchlist Engine — curated pre-IPO rumor tracking.

Manages manually curated high-profile names rumored to IPO.
Stages: rumored → confidential_filing → s1_filed → listed
Once a company files an S-1 and appears in ipo_calendar, it graduates
from the watchlist automatically.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# Curated aliases for watchlist companies whose common name differs from the
# legal name FMP uses in the IPO calendar, so normalized-name matching alone
# would miss the graduation (e.g. "SpaceX" → "Space Exploration Technologies
# Corp." / SPCX). Maps a normalized watchlist name → the calendar ticker.
_WATCHLIST_GRADUATED_ALIASES: dict[str, str] = {
    "spacex": "SPCX",
    "anthropic": "ANTR",
}

# Corporate suffixes / qualifiers stripped when normalizing a company name so
# "Anthropic" matches "Anthropic PBC", "Acme Corp." matches "Acme", etc.
_NAME_SUFFIXES = frozenset({
    "corp", "corporation", "inc", "incorporated", "pbc", "plc", "ltd",
    "limited", "llc", "holdings", "company", "co", "ordinary", "shares",
    "warrants", "class", "the",
})


def _norm_company_name(s: str) -> str:
    """Lowercase, strip punctuation + common corporate suffixes, collapse space."""
    cleaned = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    toks = [
        t for t in cleaned.split()
        if t and len(t) > 1 and t not in _NAME_SUFFIXES
    ]
    return " ".join(toks).strip()


def get_active_watchlist(region: str = "us") -> list[dict[str, Any]]:
    """Return active watchlist entries, EXCLUDING any that have graduated to the
    IPO calendar.

    A pre-IPO name that now has a real `ipo_calendar` entry (it filed an S-1 or
    scheduled an offering) belongs in the IPO calendar, not the pre-IPO radar —
    showing it in both is the duplicate the module docstring warns about (e.g.
    SpaceX/SPCX, Anthropic/ANTR). Matching is by ticker, normalized company
    name, or a curated alias for common-vs-legal name mismatches.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            true_val = "1" if is_sqlite else "TRUE"
            rows = conn.execute(text(f"""
                SELECT * FROM ipo_watchlist
                WHERE is_active = {true_val}
                  AND region = :region
                ORDER BY
                    CASE stage
                        WHEN 's1_filed' THEN 1
                        WHEN 'confidential_filing' THEN 2
                        WHEN 'rumored' THEN 3
                        ELSE 4
                    END,
                    last_private_valuation DESC NULLS LAST
            """), {"region": region}).fetchall()

            # Anything already on the IPO calendar (any non-withdrawn status) has
            # graduated and is deduped out of the pre-IPO radar below.
            cal_symbols: set[str] = set()
            cal_names: set[str] = set()
            try:
                cal = conn.execute(text("""
                    SELECT symbol, company_name FROM ipo_calendar
                    WHERE region = :region AND status != 'withdrawn'
                """), {"region": region}).fetchall()
                for sym, name in cal:
                    if sym:
                        cal_symbols.add(sym.strip().upper())
                    if name:
                        cal_names.add(_norm_company_name(name))
            except Exception as e:
                log.debug("watchlist dedup: calendar fetch failed: %s", e)

        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r._mapping)
            nm = _norm_company_name(d.get("company_name") or "")
            sym = (d.get("symbol") or "").strip().upper()
            alias = _WATCHLIST_GRADUATED_ALIASES.get(nm)
            graduated = (
                (sym and sym in cal_symbols)
                or (alias and alias in cal_symbols)
                or (nm and nm in cal_names)
            )
            if graduated:
                log.debug(
                    "ipo_watchlist: %s graduated to the calendar — hiding from radar",
                    d.get("company_name"),
                )
                continue
            out.append(d)
        return out
    except Exception as e:
        log.warning("get_active_watchlist failed: %s", e)
        return []


def add_watchlist_entry(
    company_name: str,
    region: str = "us",
    symbol: str | None = None,
    sector: str | None = None,
    stage: str = "rumored",
    last_private_valuation: float | None = None,
    estimated_timeline: str | None = None,
    source_url: str | None = None,
    notes: str | None = None,
    added_by: str = "admin",
) -> dict[str, Any]:
    """Add or update a watchlist entry."""
    try:
        eng = get_engine()
        now = datetime.now(tz=timezone.utc).isoformat()
        with eng.connect() as conn:
            if conn.engine.dialect.name == "sqlite":
                conn.execute(text("""
                    INSERT INTO ipo_watchlist (
                        company_name, symbol, region, sector, stage,
                        last_private_valuation, estimated_timeline,
                        source_url, notes, added_by, updated_at
                    ) VALUES (
                        :name, :sym, :region, :sector, :stage,
                        :val, :timeline, :url, :notes, :added_by, :now
                    )
                    ON CONFLICT(company_name, region) DO UPDATE SET
                        symbol = COALESCE(excluded.symbol, ipo_watchlist.symbol),
                        sector = COALESCE(excluded.sector, ipo_watchlist.sector),
                        stage = excluded.stage,
                        last_private_valuation = COALESCE(excluded.last_private_valuation, ipo_watchlist.last_private_valuation),
                        estimated_timeline = COALESCE(excluded.estimated_timeline, ipo_watchlist.estimated_timeline),
                        source_url = COALESCE(excluded.source_url, ipo_watchlist.source_url),
                        notes = COALESCE(excluded.notes, ipo_watchlist.notes),
                        updated_at = excluded.updated_at
                """), {
                    "name": company_name, "sym": symbol, "region": region,
                    "sector": sector, "stage": stage, "val": last_private_valuation,
                    "timeline": estimated_timeline, "url": source_url,
                    "notes": notes, "added_by": added_by, "now": now,
                })
            else:
                conn.execute(text("""
                    INSERT INTO ipo_watchlist (
                        company_name, symbol, region, sector, stage,
                        last_private_valuation, estimated_timeline,
                        source_url, notes, added_by, updated_at
                    ) VALUES (
                        :name, :sym, :region, :sector, :stage,
                        :val, :timeline, :url, :notes, :added_by, :now
                    )
                    ON CONFLICT (company_name, region) DO UPDATE SET
                        symbol = COALESCE(EXCLUDED.symbol, ipo_watchlist.symbol),
                        sector = COALESCE(EXCLUDED.sector, ipo_watchlist.sector),
                        stage = EXCLUDED.stage,
                        last_private_valuation = COALESCE(EXCLUDED.last_private_valuation, ipo_watchlist.last_private_valuation),
                        estimated_timeline = COALESCE(EXCLUDED.estimated_timeline, ipo_watchlist.estimated_timeline),
                        source_url = COALESCE(EXCLUDED.source_url, ipo_watchlist.source_url),
                        notes = COALESCE(EXCLUDED.notes, ipo_watchlist.notes),
                        updated_at = EXCLUDED.updated_at
                """), {
                    "name": company_name, "sym": symbol, "region": region,
                    "sector": sector, "stage": stage, "val": last_private_valuation,
                    "timeline": estimated_timeline, "url": source_url,
                    "notes": notes, "added_by": added_by, "now": now,
                })
            conn.commit()
        return {"ok": True, "company_name": company_name}
    except Exception as e:
        log.exception("add_watchlist_entry(%s) failed: %s", company_name, e)
        return {"ok": False, "error": str(e)}


def remove_watchlist_entry(company_name: str, region: str = "us") -> dict[str, Any]:
    """Soft-delete a watchlist entry by setting is_active=false."""
    try:
        eng = get_engine()
        now = datetime.now(tz=timezone.utc).isoformat()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            false_val = "0" if is_sqlite else "FALSE"
            conn.execute(text(f"""
                UPDATE ipo_watchlist
                SET is_active = {false_val}, updated_at = :now
                WHERE company_name = :name AND region = :region
            """), {"name": company_name, "region": region, "now": now})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.warning("remove_watchlist_entry(%s) failed: %s", company_name, e)
        return {"ok": False, "error": str(e)}


def seed_initial_watchlist() -> dict[str, Any]:
    """Seed the watchlist with well-known pre-IPO names.

    Called once on first deploy or manually. Idempotent via upsert.
    """
    entries = [
        {
            "company_name": "SpaceX",
            "sector": "Aerospace & Defense",
            "stage": "s1_filed",
            "last_private_valuation": 350e9,
            "estimated_timeline": "2026",
            "notes": "S-1 filed. Starlink revenue growing rapidly. Most valuable private company.",
        },
        {
            "company_name": "Anthropic",
            "sector": "Artificial Intelligence",
            "stage": "s1_filed",
            "last_private_valuation": 61.5e9,
            "estimated_timeline": "2026",
            "notes": "S-1 filed. Claude AI maker. Leading frontier AI lab.",
        },
        {
            "company_name": "OpenAI",
            "sector": "Artificial Intelligence",
            "stage": "confidential_filing",
            "last_private_valuation": 852e9,
            "estimated_timeline": "2026-2027",
            "notes": "Confidential draft S-1 submitted to the SEC (Jun 2026); ~$1T IPO target, Sep–Q4 2026 window (CFO has floated 2027). Goldman Sachs + Morgan Stanley underwriting. ChatGPT maker; ~$2B/mo revenue. Last private round $852B (Mar 2026).",
        },
        {
            "company_name": "Stripe",
            "sector": "Fintech",
            "stage": "rumored",
            "last_private_valuation": 91.5e9,
            "estimated_timeline": "2026-2027",
            "notes": "Perennial IPO candidate. Payments infrastructure leader.",
        },
        {
            "company_name": "Databricks",
            "sector": "Enterprise Software",
            "stage": "rumored",
            "last_private_valuation": 62e9,
            "estimated_timeline": "2026-2027",
            "notes": "Data + AI platform. Strong enterprise traction.",
        },
        {
            "company_name": "Canva",
            "sector": "Software",
            "stage": "rumored",
            "last_private_valuation": 26e9,
            "estimated_timeline": "2026-2027",
            "notes": "Design platform. Profitable, 185M+ monthly active users.",
        },
        {
            "company_name": "Discord",
            "sector": "Social / Communication",
            "stage": "rumored",
            "last_private_valuation": 15e9,
            "estimated_timeline": "TBD",
            "notes": "Community platform. 200M+ MAU, growing ad revenue.",
        },
        {
            "company_name": "Plaid",
            "sector": "Fintech",
            "stage": "rumored",
            "last_private_valuation": 13.4e9,
            "estimated_timeline": "TBD",
            "notes": "Financial data connectivity. Powers thousands of fintech apps.",
        },
    ]

    count = 0
    for e in entries:
        r = add_watchlist_entry(**e)
        if r.get("ok"):
            count += 1

    log.info("ipo_watchlist: seeded %d entries", count)
    return {"ok": True, "count": count}
