"""Quick check of batch processing results."""
from sqlalchemy import text
from app.db import get_engine

eng = get_engine()
with eng.connect() as conn:
    r1 = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM data_freshness "
        "WHERE source = 'analyst_debate'"
    )).fetchone()
    print(f"Symbols with analyst_debate freshness: {r1[0]}")

    r2 = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM analyst_research "
        "WHERE run_ts >= now() - interval '3 days'"
    )).fetchone()
    print(f"Symbols analyzed in last 3 days: {r2[0]}")

    # Check analyst_rankings columns
    cols = conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'analyst_rankings' ORDER BY ordinal_position"
    )).fetchall()
    print(f"analyst_rankings columns: {[c[0] for c in cols]}")

    r5 = conn.execute(text(
        "SELECT COUNT(*) FROM analyst_rankings "
        "WHERE run_ts >= now() - interval '7 days'"
    )).fetchone()
    print(f"Total rankings (last 7d): {r5[0]}")

    r6 = conn.execute(text(
        "SELECT COUNT(*) FROM analyst_rankings "
        "WHERE analyst_view = 'POSITIVE' AND run_ts >= now() - interval '14 days'"
    )).fetchone()
    print(f"POSITIVE rankings (last 14d): {r6[0]}")

    # Total unique symbols ever analyzed with debate (thesis_json has bull_cases)
    r7 = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM analyst_research "
        "WHERE thesis_json IS NOT NULL AND thesis_json::text LIKE '%bull_cases%'"
    )).fetchone()
    print(f"Symbols with debate (bull_cases in thesis_json): {r7[0]}")

    # Sample of recent debate symbols
    r8 = conn.execute(text(
        "SELECT symbol, last_refreshed FROM data_freshness "
        "WHERE source = 'analyst_debate' "
        "ORDER BY last_refreshed DESC LIMIT 10"
    )).fetchall()
    print(f"Latest debate symbols: {[(r[0], str(r[1])[:19]) for r in r8]}")

    # Total unique symbols in analyst_research
    r9 = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM analyst_research"
    )).fetchone()
    print(f"Total unique symbols in analyst_research: {r9[0]}")

    # Symbols with conviction >= 7 (high quality)
    r10 = conn.execute(text(
        "SELECT COUNT(DISTINCT symbol) FROM analyst_rankings "
        "WHERE conviction >= 7 AND run_ts >= now() - interval '14 days'"
    )).fetchone()
    print(f"High conviction (>=7) rankings (last 14d): {r10[0]}")
