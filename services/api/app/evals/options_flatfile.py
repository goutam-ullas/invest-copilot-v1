# app/evals/options_flatfile.py
"""Polygon OPTIONS flat-file ingest -> per-underlying daily put/call VOLUME positioning panel (research only).

Clones the survivorship-free flat-file pattern of `polygon_flatfile.py` (equity day-aggs) for OPRA OPTIONS
day-aggs. Each daily file holds EVERY option contract that traded that day (~390k rows), so aggregating volume
by underlying + contract type gives a survivorship-free put/call FLOW panel with no per-contract storage.

ENTITLEMENT (measured 2026-07-26, Options Starter tier): GetObject works only for a ~2-YEAR ROLLING window
(2024-08+ downloadable; 2024-07 -> 403). Like the equity panel, DEPTH ACCUMULATES going forward — archive now.

CONTRACT TICKER format: `O:<ROOT><YYMMDD><C|P><strike*1000 (8 digits)>` e.g. O:A260618C00115000 = underlying A,
expiry 2026-06-18, Call, strike 115.000. The trailing 15 chars are fixed (YYMMDD + C/P + 8-digit strike); the
root (variable length) is everything before. Files carry OHLCV+VOLUME+transactions only (NO open interest).

Writes to `options_day_signals` (underlying, ts, call_volume, put_volume, total_volume, n_call, n_put). The
trading day comes from the FILENAME (authoritative), NOT window_start (ns epoch, easy to mis-convert). Idempotent
+ resumable via `options_ingest_log`. Self-contained (inline S3) so it runs on the Fly worker (which holds the
POLYGON_S3 creds) shipped over stdin, without a deploy. NEVER trades or moves money.

    python -m app.evals.options_flatfile --start 2024-08-01 --end 2026-07-25
"""
from __future__ import annotations

import gzip
import io
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from sqlalchemy import text

try:
    from ..db import get_engine            # normal package import (local tests, `-m app.evals.options_flatfile`)
except ImportError:                        # shipped standalone to /tmp on the Fly worker -> absolute import
    import sys
    sys.path.insert(0, "/app")
    from app.db import get_engine

log = logging.getLogger(__name__)

BUCKET = "flatfiles"
ENDPOINT = "https://files.polygon.io"
OPT_DAY_AGGS = "us_options_opra/day_aggs_v1"
MIN_CONTRACT_VOL = int(os.getenv("OPT_MIN_CONTRACT_VOL", "1"))   # ignore 0-volume rows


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
        CREATE TABLE IF NOT EXISTS options_day_signals (
          underlying   TEXT NOT NULL,
          ts           DATE NOT NULL,
          call_volume  BIGINT,
          put_volume   BIGINT,
          total_volume BIGINT,
          n_call       INTEGER,
          n_put        INTEGER,
          PRIMARY KEY (underlying, ts)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_opt_sig_ts ON options_day_signals(ts)"))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS options_ingest_log (
          day          DATE PRIMARY KEY,
          underlyings  INTEGER,
          rows_seen    INTEGER,
          ingested_at  TIMESTAMPTZ DEFAULT now()
        )
    """))
    conn.commit()


def parse_contract(ticker: str):
    """`O:A260618C00115000` -> (underlying, 'C'|'P', strike). None on malformed. Root = everything before the
    fixed trailing 15 chars (YYMMDD[6] + type[1] + strike[8])."""
    if not ticker.startswith("O:"):
        return None
    body = ticker[2:]
    if len(body) < 16:
        return None
    strike_s = body[-8:]; cp = body[-9]; root = body[:-15]
    if cp not in ("C", "P") or not root or not strike_s.isdigit():
        return None
    return root, cp, int(strike_s) / 1000.0


def aggregate_day(raw: str) -> dict:
    """{underlying: {'call_vol','put_vol','n_call','n_put'}} from one day-agg CSV. Robust to header order."""
    lines = raw.splitlines()
    if not lines:
        return {}
    hdr = lines[0].split(",")
    ix = {c: i for i, c in enumerate(hdr)}
    if "ticker" not in ix or "volume" not in ix:
        raise RuntimeError(f"unexpected header: {lines[0]}")
    ti, vi = ix["ticker"], ix["volume"]
    agg: dict = {}
    for ln in lines[1:]:
        p = ln.split(",")
        if len(p) <= max(ti, vi):
            continue
        try:
            vol = int(float(p[vi]))
        except (ValueError, IndexError):
            continue
        if vol < MIN_CONTRACT_VOL:
            continue
        pc = parse_contract(p[ti].strip())
        if not pc:
            continue
        und, cp, _strike = pc
        a = agg.get(und)
        if a is None:
            a = agg[und] = {"call_vol": 0, "put_vol": 0, "n_call": 0, "n_put": 0}
        if cp == "C":
            a["call_vol"] += vol; a["n_call"] += 1
        else:
            a["put_vol"] += vol; a["n_put"] += 1
    return agg


def entitled_days(s3, start: str, end: str) -> Iterator[tuple[str, str]]:
    d0, d1 = datetime.strptime(start, "%Y-%m-%d").date(), datetime.strptime(end, "%Y-%m-%d").date()
    cur = date(d0.year, d0.month, 1)
    paginator = s3.get_paginator("list_objects_v2")
    while cur <= d1:
        prefix = f"{OPT_DAY_AGGS}/{cur.year}/{cur.month:02d}/"
        for page in paginator.paginate(Bucket=BUCKET, Prefix=prefix):
            for o in page.get("Contents", []):
                key = o["Key"]; day = key.rsplit("/", 1)[-1].replace(".csv.gz", "")
                try:
                    dd = datetime.strptime(day, "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d0 <= dd <= d1:
                    yield day, key
        cur = date(cur.year + (cur.month // 12), (cur.month % 12) + 1, 1)


def _copy_day(raw_conn, day: str, agg: dict) -> int:
    if not agg:
        return 0
    cur = raw_conn.cursor()
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS _opt_stage (underlying TEXT, ts DATE, call_volume BIGINT, "
                "put_volume BIGINT, total_volume BIGINT, n_call INTEGER, n_put INTEGER) ON COMMIT DROP")
    buf = io.StringIO()
    for und, a in agg.items():
        if len(und) > 12:
            continue
        tot = a["call_vol"] + a["put_vol"]
        buf.write(f"{und},{day},{a['call_vol']},{a['put_vol']},{tot},{a['n_call']},{a['n_put']}\n")
    buf.seek(0)
    cur.copy_expert("COPY _opt_stage (underlying,ts,call_volume,put_volume,total_volume,n_call,n_put) "
                    "FROM STDIN WITH (FORMAT csv)", buf)
    cur.execute("""
        INSERT INTO options_day_signals (underlying,ts,call_volume,put_volume,total_volume,n_call,n_put)
        SELECT underlying,ts,call_volume,put_volume,total_volume,n_call,n_put FROM _opt_stage
        ON CONFLICT (underlying, ts) DO NOTHING
    """)
    n = cur.rowcount
    cur.execute("DROP TABLE IF EXISTS _opt_stage")
    raw_conn.commit(); cur.close()
    return n


def run(*, start: str = "2024-08-01", end: str | None = None, limit_days: int | None = None,
        progress_every: int = 10) -> dict[str, Any]:
    end = end or date.today().isoformat()
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
        done = {r[0].isoformat() for r in conn.execute(text("SELECT day FROM options_ingest_log")).fetchall()}
    s3 = _s3()
    raw_conn = eng.raw_connection()
    stats = {"days_done": 0, "days_denied": 0, "underlyings": 0, "errors": 0, "first_day": None, "last_day": None}
    try:
        todo = [(d, k) for d, k in entitled_days(s3, start, end) if d not in done]
        if limit_days:
            todo = todo[:limit_days]
        log.info("options flatfile ingest: %d days", len(todo))
        for n, (day, key) in enumerate(todo, 1):
            try:
                body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
            except Exception as e:
                code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
                if str(code) in ("403", "AccessDenied"):
                    stats["days_denied"] += 1; continue
                stats["errors"] += 1; log.warning("get %s failed: %s", key, str(e)[:120]); continue
            try:
                agg = aggregate_day(gzip.decompress(body).decode())
                w = _copy_day(raw_conn, day, agg)
                cur = raw_conn.cursor()
                cur.execute("INSERT INTO options_ingest_log (day, underlyings, rows_seen) VALUES (%s,%s,%s) "
                            "ON CONFLICT (day) DO UPDATE SET underlyings=EXCLUDED.underlyings, ingested_at=now()",
                            (day, len(agg), w))
                raw_conn.commit(); cur.close()
                stats["days_done"] += 1; stats["underlyings"] += w
                stats["first_day"] = stats["first_day"] or day; stats["last_day"] = day
                if n % progress_every == 0:
                    log.info("… %d/%d days, %d underlying-rows", n, len(todo), stats["underlyings"])
                    try:
                        open("/tmp/opt_ingest_progress.txt", "w").write(f"{n}/{len(todo)} last={day}")
                    except Exception:
                        pass
            except Exception as e:
                stats["errors"] += 1; log.warning("parse/insert %s failed: %s", key, str(e)[:160])
    finally:
        try:
            raw_conn.close()
        except Exception:
            pass
    return stats


def archive_recent(*, days_back: int = 20) -> dict[str, Any]:
    """The forward-archive job (schedule it): ingest the last `days_back` days so the panel keeps accumulating
    before the 2-year entitlement window slides past them."""
    end = date.today().isoformat()
    start = (date.today() - timedelta(days=days_back)).isoformat()
    stats = run(start=start, end=end); stats["mode"] = "archive"; stats["window"] = f"{start}..{end}"
    return stats


def panel_summary() -> dict[str, Any]:
    with get_engine().connect() as c:
        row = c.execute(text("SELECT count(*), count(DISTINCT underlying), min(ts), max(ts) "
                             "FROM options_day_signals")).fetchone()
        days = c.execute(text("SELECT count(DISTINCT ts) FROM options_day_signals")).scalar()
        return {"rows": row[0], "underlyings": row[1], "min_ts": str(row[2]), "max_ts": str(row[3]),
                "trading_days": days}


if __name__ == "__main__":
    import argparse
    import json
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2024-08-01"); ap.add_argument("--end", default=None)
    ap.add_argument("--limit-days", type=int, default=None)
    ap.add_argument("--archive", action="store_true"); ap.add_argument("--days-back", type=int, default=20)
    a = ap.parse_args()
    print(json.dumps(archive_recent(days_back=a.days_back) if a.archive
                     else run(start=a.start, end=a.end, limit_days=a.limit_days), indent=2, default=str))
    print(json.dumps(panel_summary(), indent=2, default=str))
