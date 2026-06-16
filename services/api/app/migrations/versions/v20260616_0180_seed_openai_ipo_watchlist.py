from __future__ import annotations

# Add OpenAI to the pre-IPO watchlist (2026-06-16).
#
# OpenAI submitted a CONFIDENTIAL draft S-1 to the SEC (~Jun 8-9 2026), so the
# accurate stage is `confidential_filing` (not the public `s1_filed`). Shipped
# as a migration because the watchlist seed (seed_initial_watchlist) is not run
# on deploy — only the migration runner is (fly.toml release_command). Idempotent
# upsert on (company_name, region), mirroring ipo_watchlist_engine.add_watchlist_entry,
# so re-runs and a fresh seed_initial_watchlist both no-op safely.

from datetime import datetime, timezone

from sqlalchemy import text

_OPENAI = {
    "name": "OpenAI",
    "sym": None,
    "region": "us",
    "sector": "Artificial Intelligence",
    "stage": "confidential_filing",
    "val": 852e9,
    "timeline": "2026-2027",
    "url": "https://openai.com/index/openai-submits-confidential-s-1/",
    "notes": (
        "Confidential draft S-1 submitted to the SEC (Jun 2026); ~$1T IPO target, "
        "Sep-Q4 2026 window (CFO has floated 2027). Goldman Sachs + Morgan Stanley "
        "underwriting. ChatGPT maker; ~$2B/mo revenue. Last private round $852B (Mar 2026)."
    ),
    "added_by": "migration",
}


def upgrade(conn) -> None:
    excluded = "excluded" if conn.engine.dialect.name == "sqlite" else "EXCLUDED"
    params = {**_OPENAI, "now": datetime.now(tz=timezone.utc).isoformat()}
    conn.execute(
        text(
            f"""
            INSERT INTO ipo_watchlist (
                company_name, symbol, region, sector, stage,
                last_private_valuation, estimated_timeline,
                source_url, notes, added_by, updated_at
            ) VALUES (
                :name, :sym, :region, :sector, :stage,
                :val, :timeline, :url, :notes, :added_by, :now
            )
            ON CONFLICT (company_name, region) DO UPDATE SET
                sector = COALESCE({excluded}.sector, ipo_watchlist.sector),
                stage = {excluded}.stage,
                last_private_valuation = COALESCE({excluded}.last_private_valuation, ipo_watchlist.last_private_valuation),
                estimated_timeline = COALESCE({excluded}.estimated_timeline, ipo_watchlist.estimated_timeline),
                source_url = COALESCE({excluded}.source_url, ipo_watchlist.source_url),
                notes = COALESCE({excluded}.notes, ipo_watchlist.notes),
                updated_at = {excluded}.updated_at
            """
        ),
        params,
    )
