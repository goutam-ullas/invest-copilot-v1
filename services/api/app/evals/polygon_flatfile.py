# app/evals/polygon_flatfile.py
"""Polygon FLAT-FILE ingest -> survivorship-free point-in-time daily price panel (research only).

WHY THIS EXISTS (measured 2026-07-17, do not re-derive):
  * The Polygon aggs API AND flat files are BOTH capped at a 5-YEAR ROLLING window (2021-07 GetObject -> 403,
    2021-08 -> OK, on 2026-07-17). The 2003-2026 catalog is LISTABLE but not downloadable. So flat files buy NO
    extra DEPTH; real 2003+ depth needs a plan upgrade.
  * What flat files DO buy — and it matters more — is a SURVIVORSHIP-FREE UNIVERSE. Each day file holds the
    COMPLETE listed universe that day (~11k tickers, ~5.1k liquid), INCLUDING names later delisted/acquired.
    Our whole backtest universe was 1240 = TODAY's survivors, so every prior result is survivorship-biased and
    that bias is the same order of magnitude as the 0.01-0.03 effects being adjudicated.
  * Power: ~370-580 names/anchor -> ~5000 -> ~8x cells -> MDE ~0.018 -> ~0.006, which finally makes the banked
    effects (blend +0.018, FUND@63d +0.023, H3 contra +0.028) adjudicable.
  * THE WINDOW SLIDES: we lose a month of history every month (2021-01..07 is already unrefetchable). Archive
    now; depth then ACCUMULATES going forward.

DESIGN NOTES:
  * Writes to `pit_price_daily`, NOT `market_price_daily`. The prod table is read by the live app and already
    has a known dual-source duplicate-row problem; this panel is research-only and must not pollute it.
  * The trading date comes from the FILENAME (window_start is a ns epoch at ET-midnight and is easy to
    mis-convert). The filename is the authoritative trading day.
  * PIT universe is derived FROM THE PANEL ITSELF: if a ticker has a bar on day D it was listed and trading on
    D. No list/delist table needed -> survivorship-free BY CONSTRUCTION.
  * Idempotent + resumable via `pit_ingest_log`; safe to re-run.

    python -m app.evals.polygon_flatfile --start 2021-08-01 --end 2026-07-17
"""
from __future__ import annotations

import gzip
import io
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

BUCKET = "flatfiles"
ENDPOINT = "https://files.polygon.io"
DAY_AGGS = "us_stocks_sip/day_aggs_v1"

# liquidity gate (keeps the panel to the tradable universe: 11.1k tickers -> ~5.1k)
MIN_CLOSE = float(os.getenv("PIT_MIN_CLOSE", "5"))
MIN_DOLLAR_VOL = float(os.getenv("PIT_MIN_DOLLAR_VOL", "1000000"))


def _s3():
    import boto3
    from botocore.config import Config
    kid = os.environ.get("POLYGON_S3_ACCESS_KEY_ID")
    sec = os.environ.get("POLYGON_S3_SECRET_ACCESS_KEY")
    if not kid or not sec:
        raise RuntimeError("POLYGON_S3_ACCESS_KEY_ID / POLYGON_S3_SECRET_ACCESS_KEY not set")
    return boto3.Session(aws_access_key_id=kid, aws_secret_access_key=sec).client(
        "s3", endpoint_url=ENDPOINT,
        config=Config(signature_version="s3v4", retries={"max_attempts": 4}, max_pool_connections=16))


def ensure_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS pit_price_daily (
          symbol       TEXT NOT NULL,
          ts           DATE NOT NULL,
          open         REAL,
          high         REAL,
          low          REAL,
          close        REAL,
          volume       BIGINT,
          transactions INTEGER,
          PRIMARY KEY (symbol, ts)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_pit_price_ts ON pit_price_daily(ts)"))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS pit_ingest_log (
          day          DATE PRIMARY KEY,
          rows_written INTEGER,
          rows_seen    INTEGER,
          ingested_at  TIMESTAMPTZ DEFAULT now()
        )
    """))
    conn.commit()


def entitled_days(s3, start: str, end: str) -> Iterator[tuple[str, str]]:
    """Yield (YYYY-MM-DD, key) for day files in [start, end]. Listing is entitled for the full catalog;
    GetObject is only entitled inside the 5y window, so DENIED days are skipped by the caller."""
    d0, d1 = datetime.strptime(start, "%Y-%m-%d").date(), datetime.strptime(end, "%Y-%m-%d").date()
    cur = date(d0.year, d0.month, 1)
    paginator = s3.get_paginator("list_objects_v2")
    while cur <= d1:
        prefix = f"{DAY_AGGS}/{cur.year}/{cur.month:02d}/"
        for page in paginator.paginate(Bucket=BUCKET, Prefix=prefix):
            for o in page.get("Contents", []):
                key = o["Key"]
                day = key.rsplit("/", 1)[-1].replace(".csv.gz", "")
                try:
                    dd = datetime.strptime(day, "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d0 <= dd <= d1:
                    yield day, key
        cur = date(cur.year + (cur.month // 12), (cur.month % 12) + 1, 1)


def _parse(raw: str) -> list[tuple]:
    lines = raw.splitlines()
    if not lines:
        return []
    hdr = lines[0].split(",")
    ix = {c: i for i, c in enumerate(hdr)}
    need = ("ticker", "open", "high", "low", "close", "volume", "transactions")
    if not all(c in ix for c in need):
        raise RuntimeError(f"unexpected header: {lines[0]}")
    out = []
    for ln in lines[1:]:
        p = ln.split(",")
        if len(p) < len(hdr):
            continue
        try:
            close = float(p[ix["close"]])
            vol = float(p[ix["volume"]])
        except (ValueError, IndexError):
            continue
        if close < MIN_CLOSE or close * vol < MIN_DOLLAR_VOL:
            continue
        tkr = p[ix["ticker"]].strip().upper()
        if not tkr or len(tkr) > 12:
            continue
        def f(c):
            try:
                return float(p[ix[c]])
            except (ValueError, IndexError):
                return None
        def i(c):
            try:
                return int(float(p[ix[c]]))
            except (ValueError, IndexError):
                return None
        out.append((tkr, f("open"), f("high"), f("low"), close, i("volume"), i("transactions")))
    return out


def _copy_day(raw_conn, day: str, rows: list[tuple]) -> int:
    """COPY into a temp table then upsert — fast + idempotent."""
    if not rows:
        return 0
    cur = raw_conn.cursor()
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS _pit_stage "
                "(symbol TEXT, ts DATE, open REAL, high REAL, low REAL, close REAL, "
                " volume BIGINT, transactions INTEGER) ON COMMIT DROP")
    buf = io.StringIO()
    for (t, o, h, l, c, v, n) in rows:
        buf.write(f"{t},{day},{'' if o is None else o},{'' if h is None else h},"
                  f"{'' if l is None else l},{c},{'' if v is None else v},{'' if n is None else n}\n")
    buf.seek(0)
    cur.copy_expert("COPY _pit_stage (symbol,ts,open,high,low,close,volume,transactions) "
                    "FROM STDIN WITH (FORMAT csv)", buf)
    cur.execute("""
        INSERT INTO pit_price_daily (symbol,ts,open,high,low,close,volume,transactions)
        SELECT symbol,ts,open,high,low,close,volume,transactions FROM _pit_stage
        ON CONFLICT (symbol, ts) DO NOTHING
    """)
    n = cur.rowcount
    cur.execute("DROP TABLE IF EXISTS _pit_stage")
    raw_conn.commit()
    cur.close()
    return n


def run(*, start: str = "2021-08-01", end: str | None = None, limit_days: int | None = None,
        progress_every: int = 25) -> dict[str, Any]:
    end = end or date.today().isoformat()
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
        done = {r[0].isoformat() for r in conn.execute(text("SELECT day FROM pit_ingest_log")).fetchall()}
    s3 = _s3()
    raw_conn = eng.raw_connection()

    stats = {"days_done": 0, "days_skipped_present": 0, "days_denied": 0, "rows": 0, "errors": 0,
             "first_day": None, "last_day": None}
    try:
        todo = [(d, k) for d, k in entitled_days(s3, start, end) if d not in done]
        if limit_days:
            todo = todo[:limit_days]
        log.info("flatfile ingest: %d days to fetch", len(todo))
        for n, (day, key) in enumerate(todo, 1):
            try:
                body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
            except Exception as e:
                code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
                if str(code) in ("403", "AccessDenied"):
                    stats["days_denied"] += 1          # outside the 5y entitlement window
                    continue
                stats["errors"] += 1
                log.warning("get %s failed: %s", key, str(e)[:120])
                continue
            try:
                rows = _parse(gzip.decompress(body).decode())
                seen = len(rows)
                w = _copy_day(raw_conn, day, rows)
                cur = raw_conn.cursor()
                cur.execute("INSERT INTO pit_ingest_log (day, rows_written, rows_seen) VALUES (%s,%s,%s) "
                            "ON CONFLICT (day) DO UPDATE SET rows_written=EXCLUDED.rows_written, "
                            "rows_seen=EXCLUDED.rows_seen, ingested_at=now()", (day, w, seen))
                raw_conn.commit()
                cur.close()
                stats["rows"] += w
                stats["days_done"] += 1
                stats["first_day"] = stats["first_day"] or day
                stats["last_day"] = day
                if n % progress_every == 0:
                    log.info("… %d/%d days, %d rows", n, len(todo), stats["rows"])
                    try:
                        open("/tmp/pit_progress.txt", "w").write(
                            f"{n}/{len(todo)} days rows={stats['rows']} last={day} denied={stats['days_denied']}")
                    except Exception:
                        pass
            except Exception as e:
                stats["errors"] += 1
                log.warning("parse/insert %s failed: %s", key, str(e)[:160])
    finally:
        try:
            raw_conn.close()
        except Exception:
            pass
    return stats


def archive_recent(*, days_back: int = 45) -> dict[str, Any]:
    """STEP 3 — the archive job. Ingest the last `days_back` days (idempotent; already-ingested days skip).

    WHY THIS MATTERS AND WHY IT IS TIME-CRITICAL: the flat-file entitlement is a 5-YEAR ROLLING window. Every
    month that passes, the oldest month becomes permanently unfetchable (our 2021-01..07 rows are ALREADY
    unrefetchable). Running this on a schedule means our history STOPS shrinking and instead ACCUMULATES: the
    panel keeps its 2021-07 floor while the top edge advances, so in 5 years we hold 10 years of PIT,
    survivorship-free data — depth we cannot buy back later at any price.

    Wire as a worker/cron call: `python -m app.evals.polygon_flatfile --archive`.
    """
    end = date.today().isoformat()
    start = (date.today() - timedelta(days=days_back)).isoformat()
    stats = run(start=start, end=end)
    stats["mode"] = "archive"
    stats["window"] = f"{start}..{end}"
    return stats


def panel_summary() -> dict[str, Any]:
    eng = get_engine()
    with eng.connect() as c:
        row = c.execute(text("""SELECT count(*), count(DISTINCT symbol), min(ts), max(ts)
                                FROM pit_price_daily""")).fetchone()
        per = c.execute(text("""SELECT count(*) FROM (
                                  SELECT ts, count(*) n FROM pit_price_daily GROUP BY ts) t""")).scalar()
        avg = c.execute(text("""SELECT round(avg(n)) FROM (
                                  SELECT ts, count(*) n FROM pit_price_daily GROUP BY ts) t""")).scalar()
        return {"rows": row[0], "symbols": row[1], "min_ts": str(row[2]), "max_ts": str(row[3]),
                "trading_days": per, "avg_names_per_day": avg}


if __name__ == "__main__":
    import argparse
    import json
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2021-08-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--limit-days", type=int, default=None)
    ap.add_argument("--archive", action="store_true",
                    help="ingest only the recent window (for the scheduled archive job)")
    ap.add_argument("--days-back", type=int, default=45)
    a = ap.parse_args()
    if a.archive:
        print(json.dumps(archive_recent(days_back=a.days_back), indent=2, default=str))
    else:
        print(json.dumps(run(start=a.start, end=a.end, limit_days=a.limit_days), indent=2, default=str))
    print(json.dumps(panel_summary(), indent=2, default=str))
