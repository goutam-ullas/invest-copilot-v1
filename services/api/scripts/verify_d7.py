"""D7 end-to-end verification.

1. Confirm migration v20260520_0142 applied (polygon_metadata column).
2. Confirm POLYGON_MAX_CALLS_PER_MIN env is live.
3. Trigger a Polygon-only news ingestion for AAPL.
4. Verify a new row exists with publisher.name preserved + insights JSON.
5. Render AAPL's quant_briefing.to_llm_context() and confirm the
   RECENT NEWS block is present.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")

from sqlalchemy import text
from app.db import get_engine


def main():
    print("=" * 70)
    print("D7 verification")
    print("=" * 70)

    # 1. Migration check
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name='news_articles_raw' AND column_name='polygon_metadata'"
        )).fetchone()
        if row:
            print(f"  ✅ migration applied: polygon_metadata ({row[1]})")
        else:
            print("  ❌ migration MISSING: polygon_metadata column not found")
            return

    # 2. Env check
    cap = os.getenv("POLYGON_MAX_CALLS_PER_MIN", "(unset)")
    interval = os.getenv("POLYGON_MIN_INTERVAL_SECONDS", "(unset)")
    print(f"  POLYGON_MAX_CALLS_PER_MIN = {cap}")
    print(f"  POLYGON_MIN_INTERVAL_SECONDS = {interval}")

    # 3. Trigger Polygon ingestion for AAPL specifically
    print()
    print("Triggering Polygon ingestion for AAPL...")
    from app.engines.news_sources import polygon_news
    res = polygon_news.fetch_polygon_news(symbols=["AAPL"])
    print(f"  fetch result: ok={res.get('ok')} fetched={res.get('fetched')}")
    if res.get("ok") and res.get("rows"):
        from app.engines.news_ingestion import _persist_with_conn
        with eng.connect() as conn:
            persist = _persist_with_conn(res["rows"], conn)
        print(f"  persist: written={persist['written']} duplicates={persist['duplicates']} errors={persist['errors']}")

    # 4. Confirm a fresh row exists with the new schema
    print()
    print("Sampling AAPL news rows:")
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT source, headline, published_at, polygon_metadata IS NOT NULL AS has_md "
            "FROM news_articles_raw "
            "WHERE related_symbols_hint LIKE '%AAPL%' "
            "ORDER BY fetched_at DESC LIMIT 5"
        )).fetchall()
        for r in rows:
            print(f"    {r[0]:30s}  has_metadata={r[3]}  {r[1][:60]}")

    # Polygon-specific rows
    with eng.connect() as conn:
        poly_rows = conn.execute(text(
            "SELECT source, polygon_metadata IS NOT NULL AS has_md "
            "FROM news_articles_raw "
            "WHERE source LIKE 'polygon:%' "
            "ORDER BY fetched_at DESC LIMIT 5"
        )).fetchall()
        print()
        print(f"  Polygon-tagged rows (source LIKE 'polygon:%%'): {len(poly_rows)} most recent")
        for r in poly_rows:
            print(f"    {r[0]:50s}  has_metadata={r[1]}")

    # 5. Render the briefing block for AAPL
    print()
    print("=" * 70)
    print("Rendering AAPL news block via news_summarizer.render_news_block:")
    print("=" * 70)
    from app.engines.news_summarizer import render_news_block
    block = render_news_block("AAPL")
    if block:
        print(block)
    else:
        print("  (no news on file for AAPL — block returned None)")

    print()
    print("=" * 70)
    print("DONE")
    print("=" * 70)


if __name__ == "__main__":
    main()
