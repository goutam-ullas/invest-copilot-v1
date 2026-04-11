"""Backfill data_freshness for all symbols that already have debate data.
Then report how many symbols still need debate analysis."""
from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from app.db import get_engine

eng = get_engine()
now = datetime.now(timezone.utc).isoformat()
next_due = (datetime.now(timezone.utc) + timedelta(hours=336)).isoformat()

with eng.connect() as conn:
    # Find all symbols with debate data (bull_cases in thesis_json)
    debated = conn.execute(text(
        "SELECT DISTINCT symbol FROM analyst_research "
        "WHERE thesis_json IS NOT NULL AND thesis_json::text LIKE '%bull_cases%'"
    )).fetchall()
    debated_syms = [r[0] for r in debated]
    print(f"Found {len(debated_syms)} symbols with debate data")

    # Check which already have freshness entries
    existing = conn.execute(text(
        "SELECT symbol FROM data_freshness WHERE source = 'analyst_debate'"
    )).fetchall()
    existing_syms = {r[0] for r in existing}
    print(f"Already tracked: {len(existing_syms)}")

    # Backfill missing ones
    missing = [s for s in debated_syms if s not in existing_syms]
    print(f"Need to backfill: {len(missing)}")

    for sym in missing:
        # Use the actual run_ts from analyst_research as last_refreshed
        row = conn.execute(text(
            "SELECT run_ts FROM analyst_research "
            "WHERE symbol = :sym AND thesis_json IS NOT NULL "
            "AND thesis_json::text LIKE '%bull_cases%' "
            "ORDER BY run_ts DESC LIMIT 1"
        ), {"sym": sym}).fetchone()
        ts = str(row[0]) if row else now
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed, next_due) "
            "VALUES (:sym, 'analyst_debate', 'us', :ts, :next) "
            "ON CONFLICT (symbol, source, region) DO UPDATE "
            "SET last_refreshed = :ts, next_due = :next"
        ), {"sym": sym, "ts": ts, "next": next_due})
    conn.commit()
    print(f"Backfilled {len(missing)} symbols")

    # Final count
    final = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM data_freshness WHERE source = 'analyst_debate'"
    )).fetchone()
    print(f"Total symbols with debate freshness: {final[0]}")

    # Check universe gap
    universe = conn.execute(text(
        "SELECT symbol FROM universe_scores "
        "WHERE view = 'POSITIVE' AND region = 'us' "
        "AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = 'us') "
        "ORDER BY score_composite DESC NULLS LAST LIMIT 500"
    )).fetchall()
    universe_syms = {r[0] for r in universe}
    print(f"Universe top POSITIVE: {len(universe_syms)}")

    already_debated = universe_syms & set(debated_syms)
    need_debate = universe_syms - set(debated_syms)
    print(f"Already debated from universe: {len(already_debated)}")
    print(f"Still need debate: {len(need_debate)}")
    if need_debate:
        print(f"Sample needing debate: {sorted(need_debate)[:20]}")
