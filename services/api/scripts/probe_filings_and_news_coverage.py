"""Diagnostic probe for two questions raised in the AAPL forensic
follow-up (2026-05-20):

1. Is the 10-Q Item 2 MD&A extraction gap AAPL-only or universe-wide?
   How many symbols have 10-Q text on file but no Item 2 extraction?

2. Do we have a credible news feed for all symbols? What's the source
   distribution, freshness, and volume?

Read-only — emits a summary table to stdout. Run via:
  flyctl ssh console --app api-morning-silence-6501 \
    -C "bash -lc 'cd /app && PYTHONPATH=. python scripts/probe_filings_and_news_coverage.py'"
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")

from sqlalchemy import text
from app.db import get_engine


def probe_filings(conn) -> None:
    print()
    print("=" * 72)
    print("PART 1 - 10-Q Item 2 MD&A backfill scope (universe-wide)")
    print("=" * 72)
    r = conn.execute(text("""
        SELECT
          COUNT(DISTINCT symbol) FILTER (WHERE doc_type IN ('10-Q','10-q') AND section='FILING') AS sym_with_10q,
          COUNT(*) FILTER (WHERE doc_type IN ('10-Q','10-q') AND section='FILING') AS total_10q,
          COUNT(DISTINCT symbol) FILTER (WHERE section='ITEM_2_MDA_10Q') AS sym_with_item2,
          COUNT(*) FILTER (WHERE section='ITEM_2_MDA_10Q') AS total_item2
        FROM company_docs
    """)).fetchone()
    print(f"  Symbols with at least 1 10-Q FILING row : {r[0]}")
    print(f"  Total 10-Q FILING rows (raw text)       : {r[1]}")
    print(f"  Symbols with ITEM_2_MDA_10Q extraction  : {r[2]}")
    print(f"  Total ITEM_2_MDA_10Q rows (extracted)   : {r[3]}")
    if r[0]:
        print(f"  Coverage                                : {100*r[2]/r[0]:.1f}% of 10-Q-bearing symbols have Item 2 extracted")
    print()

    # Symbols pending backfill — count of 10-Q FILING rows with no sibling extraction
    pending = conn.execute(text("""
        SELECT COUNT(DISTINCT cd.symbol) AS sym,
               COUNT(*) AS rows_pending
        FROM company_docs cd
        WHERE cd.doc_type IN ('10-Q','10-q')
          AND cd.section = 'FILING'
          AND cd.content IS NOT NULL
          AND LENGTH(cd.content) > 5000
          AND NOT EXISTS (
            SELECT 1 FROM company_docs sib
            WHERE sib.symbol = cd.symbol
              AND sib.section = 'ITEM_2_MDA_10Q'
              AND sib.metadata_json->>'accession_no' = cd.metadata_json->>'accession_no'
          )
    """)).fetchone()
    print(f"  PENDING backfill: {pending[1]} 10-Q FILING rows across {pending[0]} symbols")
    print()

    # Comparison with 10-K extraction coverage as a baseline
    print("  10-K coverage (existing extraction):")
    rk = conn.execute(text("""
        SELECT
          COUNT(DISTINCT symbol) FILTER (WHERE doc_type IN ('10-K','10-k') AND section='FILING') AS sym_with_10k,
          COUNT(DISTINCT symbol) FILTER (WHERE section='ITEM_7_MDA') AS sym_with_item7,
          COUNT(DISTINCT symbol) FILTER (WHERE section='ITEM_1A_RISK_FACTORS') AS sym_with_item1a,
          COUNT(DISTINCT symbol) FILTER (WHERE section='ITEM_1_BUSINESS') AS sym_with_item1
        FROM company_docs
    """)).fetchone()
    print(f"    Symbols with 10-K FILING       : {rk[0]}")
    print(f"    Symbols with ITEM_7_MDA        : {rk[1]} ({100*rk[1]/rk[0]:.1f}%)")
    print(f"    Symbols with ITEM_1A_RISK      : {rk[2]} ({100*rk[2]/rk[0]:.1f}%)")
    print(f"    Symbols with ITEM_1_BUSINESS   : {rk[3]} ({100*rk[3]/rk[0]:.1f}%)")
    print()

    # 10-Q freshness distribution — for symbols with 10-Qs, what's their latest filed date?
    print("  10-Q latest-filed-date distribution (top 15 most-recently-filed):")
    rows = conn.execute(text("""
        SELECT symbol, MAX(published_at) AS latest_10q
        FROM company_docs
        WHERE doc_type IN ('10-Q','10-q') AND section='FILING'
        GROUP BY symbol
        ORDER BY latest_10q DESC NULLS LAST
        LIMIT 15
    """)).fetchall()
    today = datetime.now(timezone.utc)
    for sym, d in rows:
        if d is None:
            print(f"    {sym:8s} : (no date)")
            continue
        dt = d if hasattr(d, "tzinfo") else datetime.fromisoformat(str(d))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        days = (today - dt).days
        print(f"    {sym:8s} : {dt.strftime('%Y-%m-%d')}  ({days}d old)")
    print()

    # Universe-wide 10-Q age histogram
    age_buckets = conn.execute(text("""
        WITH latest AS (
          SELECT symbol, MAX(published_at) AS d
          FROM company_docs
          WHERE doc_type IN ('10-Q','10-q') AND section='FILING'
          GROUP BY symbol
        )
        SELECT
          COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - d)) / 86400 <= 90) AS fresh,
          COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - d)) / 86400 > 90 AND EXTRACT(EPOCH FROM (now() - d)) / 86400 <= 180) AS aging,
          COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - d)) / 86400 > 180 AND EXTRACT(EPOCH FROM (now() - d)) / 86400 <= 365) AS stale,
          COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - d)) / 86400 > 365) AS very_stale,
          COUNT(*) AS total
        FROM latest
    """)).fetchone()
    print("  Latest 10-Q age distribution (per symbol):")
    print(f"    ≤90 days (fresh)        : {age_buckets[0]}")
    print(f"    91-180 days (aging)     : {age_buckets[1]}")
    print(f"    181-365 days (stale)    : {age_buckets[2]}")
    print(f"    >365 days (very stale)  : {age_buckets[3]}")
    print(f"    TOTAL with any 10-Q     : {age_buckets[4]}")


def probe_news(conn) -> None:
    print()
    print("=" * 72)
    print("PART 2 - News coverage + source credibility")
    print("=" * 72)
    # Check whether the news tables exist
    try:
        cnt = conn.execute(text(
            "SELECT COUNT(*) FROM news_articles_raw"
        )).scalar()
        print(f"  news_articles_raw       : {cnt} total rows")
    except Exception as e:
        print(f"  news_articles_raw       : table missing or unreadable ({str(e)[:80]})")
        return
    try:
        cnt_ev = conn.execute(text(
            "SELECT COUNT(*) FROM news_events"
        )).scalar()
        print(f"  news_events             : {cnt_ev} total rows")
    except Exception as e:
        print(f"  news_events             : table missing ({str(e)[:80]})")

    # Column introspection so we can adapt the queries to the actual schema
    cols = conn.execute(text("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'news_articles_raw' ORDER BY ordinal_position
    """)).fetchall()
    print(f"  Columns: {[c[0] for c in cols]}")
    print()

    # Identify symbol + date + source columns dynamically
    col_set = {c[0] for c in cols}
    sym_col = next((c for c in ("symbol", "tickers", "ticker", "related_symbols_hint") if c in col_set), None)
    date_col = next((c for c in ("published_at", "publish_date", "date", "published_ts") if c in col_set), None)
    source_col = next((c for c in ("source", "publisher", "site", "domain") if c in col_set), None)

    # Universe coverage
    if sym_col:
        try:
            if sym_col == "tickers":
                sym_query = "SELECT COUNT(DISTINCT UNNEST(tickers)) FROM news_articles_raw"
            elif sym_col == "related_symbols_hint":
                # array column in postgres or comma-separated TEXT — try array path first
                ck = conn.execute(text("""
                    SELECT data_type FROM information_schema.columns
                    WHERE table_name='news_articles_raw' AND column_name='related_symbols_hint'
                """)).fetchone()
                if ck and ck[0] == 'ARRAY':
                    sym_query = "SELECT COUNT(DISTINCT s) FROM news_articles_raw, UNNEST(related_symbols_hint) AS s"
                else:
                    sym_query = "SELECT COUNT(DISTINCT related_symbols_hint) FROM news_articles_raw"
            else:
                sym_query = f"SELECT COUNT(DISTINCT {sym_col}) FROM news_articles_raw"
            unique_syms = conn.execute(text(sym_query)).scalar()
            print(f"  Unique symbols with news     : {unique_syms}")
        except Exception as e:
            print(f"  Symbol count failed: {e}")

    # Detect column type (some deploys store published_at as TEXT not timestamp)
    date_col_type = None
    if date_col:
        try:
            tr = conn.execute(text(f"""
                SELECT data_type FROM information_schema.columns
                WHERE table_name = 'news_articles_raw' AND column_name = '{date_col}'
            """)).fetchone()
            date_col_type = tr[0] if tr else None
            print(f"  date column '{date_col}' type: {date_col_type}")
        except Exception:
            pass

    # Cast as TIMESTAMP when stored as TEXT.
    def _cast(col: str) -> str:
        if date_col_type in ("text", "character varying"):
            return f"({col})::timestamptz"
        return col

    # Freshness
    if date_col:
        try:
            d = _cast(date_col)
            fresh = conn.execute(text(f"""
                SELECT
                  COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - {d})) / 86400 <= 7) AS last_7d,
                  COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - {d})) / 86400 <= 30) AS last_30d,
                  COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - {d})) / 86400 <= 90) AS last_90d,
                  MIN({d}) AS earliest,
                  MAX({d}) AS latest
                FROM news_articles_raw
            """)).fetchone()
            print(f"  Articles in last 7 days     : {fresh[0]}")
            print(f"  Articles in last 30 days    : {fresh[1]}")
            print(f"  Articles in last 90 days    : {fresh[2]}")
            print(f"  Earliest article            : {fresh[3]}")
            print(f"  Latest article              : {fresh[4]}")
        except Exception as e:
            print(f"  Freshness query failed: {e}")

    # Source distribution
    if source_col:
        print()
        print(f"  Top 20 sources by article count (column='{source_col}'):")
        try:
            sources = conn.execute(text(f"""
                SELECT {source_col} AS src, COUNT(*) AS n
                FROM news_articles_raw
                WHERE {source_col} IS NOT NULL
                GROUP BY {source_col}
                ORDER BY n DESC
                LIMIT 20
            """)).fetchall()
            for s, n in sources:
                print(f"    {n:8d}  {s}")
        except Exception as e:
            print(f"  Source-distribution query failed: {e}")

    # Per-symbol freshness for a hot universe sample
    print()
    print("  Per-symbol latest article (sample: AAPL/MSFT/NVDA/JPM/UBER/TSLA/LULU/EBAY/PYPL/CMCSA):")
    sample_syms = ["AAPL", "MSFT", "NVDA", "JPM", "UBER", "TSLA", "LULU", "EBAY", "PYPL", "CMCSA"]
    if sym_col and date_col:
        try:
            d = _cast(date_col)
            if sym_col == "tickers":
                rows = conn.execute(text(f"""
                    SELECT tk, MAX({d}) AS latest, COUNT(*) AS n
                    FROM news_articles_raw, UNNEST(tickers) AS tk
                    WHERE tk = ANY(:syms)
                    GROUP BY tk
                    ORDER BY latest DESC NULLS LAST
                """), {"syms": sample_syms}).fetchall()
            elif sym_col == "related_symbols_hint":
                # Try ARRAY first, then fall back to comma-text
                try:
                    rows = conn.execute(text(f"""
                        SELECT s, MAX({d}) AS latest, COUNT(*) AS n
                        FROM news_articles_raw, UNNEST(related_symbols_hint) AS s
                        WHERE s = ANY(:syms)
                        GROUP BY s
                        ORDER BY latest DESC NULLS LAST
                    """), {"syms": sample_syms}).fetchall()
                except Exception:
                    rows = []
                    for sy in sample_syms:
                        # Substring match on stringified column
                        r = conn.execute(text(f"""
                            SELECT :sym, MAX({d}), COUNT(*)
                            FROM news_articles_raw
                            WHERE related_symbols_hint LIKE :pat
                        """), {"sym": sy, "pat": f"%{sy}%"}).fetchone()
                        rows.append((sy, r[1], r[2] or 0))
            else:
                rows = conn.execute(text(f"""
                    SELECT {sym_col}, MAX({d}) AS latest, COUNT(*) AS n
                    FROM news_articles_raw
                    WHERE {sym_col} = ANY(:syms)
                    GROUP BY {sym_col}
                    ORDER BY latest DESC NULLS LAST
                """), {"syms": sample_syms}).fetchall()
            for sym, latest, n in rows:
                if latest is None:
                    print(f"    {sym:8s} : (no articles)  count={n}")
                    continue
                dt = latest if hasattr(latest, "tzinfo") else datetime.fromisoformat(str(latest))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                days = (datetime.now(timezone.utc) - dt).days
                print(f"    {sym:8s} : {dt.strftime('%Y-%m-%d')}  ({days}d ago, {n} total articles)")
            seen = {r[0] for r in rows}
            for sym in sample_syms:
                if sym not in seen:
                    print(f"    {sym:8s} : NO ARTICLES on file")
        except Exception as e:
            print(f"  Sample-symbol query failed: {e}")

    # news_events freshness if separate table
    print()
    try:
        ev_cols = conn.execute(text("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = 'news_events' ORDER BY ordinal_position
        """)).fetchall()
        ev_cols_set = {c[0] for c in ev_cols}
        print(f"  news_events columns: {[c[0] for c in ev_cols]}")
        ev_date = next((c for c in ("event_date", "published_at", "created_at") if c in ev_cols_set), None)
        ev_kind = next((c for c in ("event_type", "kind", "category") if c in ev_cols_set), None)
        if ev_date:
            r = conn.execute(text(f"""
                SELECT COUNT(*) FILTER (WHERE EXTRACT(EPOCH FROM (now() - {ev_date}))/86400 <= 30) AS last_30d,
                       MAX({ev_date}) AS latest
                FROM news_events
            """)).fetchone()
            print(f"  news_events last 30 days: {r[0]}  latest={r[1]}")
        if ev_kind:
            r = conn.execute(text(f"""
                SELECT {ev_kind}, COUNT(*) FROM news_events
                GROUP BY {ev_kind} ORDER BY COUNT(*) DESC LIMIT 10
            """)).fetchall()
            print(f"  news_events kinds: {dict(r)}")
    except Exception as e:
        print(f"  news_events probe skipped: {e}")


def main():
    eng = get_engine()
    with eng.connect() as conn:
        probe_filings(conn)
        probe_news(conn)
    print()
    print("=" * 72)
    print("DONE")
    print("=" * 72)


if __name__ == "__main__":
    main()
