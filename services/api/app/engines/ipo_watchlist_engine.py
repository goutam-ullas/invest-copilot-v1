"""IPO Watchlist Engine — curated pre-IPO rumor tracking.

Manages manually curated high-profile names rumored to IPO.
Stages: rumored → confidential_filing → s1_filed → listed
Once a company files an S-1 and appears in ipo_calendar, it graduates
from the watchlist automatically.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


def get_active_watchlist(region: str = "us") -> list[dict[str, Any]]:
    """Return all active watchlist entries."""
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
        return [dict(r._mapping) for r in rows]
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
