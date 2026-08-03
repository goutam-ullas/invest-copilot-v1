# app/evals/sharadar_ingest.py
"""Sharadar (Nasdaq Data Link) ingester -> survivorship-free deep price + PIT-fundamental research panel.

WHY: our whole session was capped by 5-year / survivor-only price data (Polygon flat files are 5y-rolling;
only 9 names go back before 2010). Sharadar is the fix: ~21,000 tickers INCLUDING DELISTED, prices 1998+,
POINT-IN-TIME fundamentals 1990+. It unlocks (a) deep cross-regime validation of value + Layer A, (b) a real
deep reverse-DCF / expectations gap, (c) a permanent survivorship-free universe for every backtest.

CRITICAL PIT DISCIPLINE (the thing that makes Sharadar clean):
  * SF1 `datekey` = the SEC FILING date (when the data was actually knowable). Backtests at anchor A must filter
    `datekey <= A`. NEVER use `calendardate`/`reportperiod` as the availability date (that leaks).
  * Ingest ONLY the AS-REPORTED dimensions ARQ/ARY/ART. The MR* (most-recent-reported) dimensions are RESTATED
    -> using them is look-ahead. We hard-exclude them.
  * SEP `closeadj` = split+dividend adjusted (use for returns); `close` = split-only; `closeunadj` = raw.

Writes to DEDICATED tables (sharadar_sep / sharadar_sf1 / sharadar_tickers), NOT prod market_price_daily or the
Polygon pit_price_daily — never mix vendors in one table (the dual-source dup-row lesson). Resumable via
sharadar_ingest_log; COPY-based; safe to re-run.

Access: Nasdaq Data Link datatables REST API (just an API key -> no QuantRocket Docker platform needed).
Set NASDAQ_DATA_LINK_API_KEY (or QUANDL_API_KEY / SHARADAR_API_KEY).

    python -m app.evals.sharadar_ingest --smoke          # verify wiring on AAPL once a key exists
    python -m app.evals.sharadar_ingest --tickers
    python -m app.evals.sharadar_ingest --sf1
    python -m app.evals.sharadar_ingest --sep --start 1998
"""
from __future__ import annotations

import io
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any, Iterator

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

BASE = "https://data.nasdaq.com/api/v3/datatables/SHARADAR"
AS_REPORTED_DIMS = ("ARQ", "ARY", "ART")   # as-reported only; NEVER MRQ/MRY/MRT (restated -> look-ahead)

# curated SF1 numeric fields (everything the value/expectations/quality/reverse-DCF layers need)
SF1_NUM = (
    "revenue", "gp", "opinc", "ebit", "ebitda", "netinc", "eps", "epsdil", "dps",
    "ncfo", "capex", "fcf", "assets", "liabilities", "equity", "debt", "cashneq", "netdebt",
    "sharesbas", "sharewadil", "workingcapital", "tangibles", "invcap",
    "marketcap", "ev", "price", "pe", "pe1", "pb", "ps", "evebit", "evebitda",
    "grossmargin", "netmargin", "ebitdamargin", "roe", "roic", "roa", "de", "currentratio", "divyield",
)


def _key() -> str:
    for k in ("NASDAQ_DATA_LINK_API_KEY", "QUANDL_API_KEY", "SHARADAR_API_KEY", "NDL_API_KEY"):
        v = os.getenv(k)
        if v:
            return v.strip()
    raise RuntimeError("no Nasdaq Data Link API key (set NASDAQ_DATA_LINK_API_KEY)")


def _get(url: str) -> dict:
    last = None
    for i in range(6):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            last = e
            msg = str(e)
            if "429" in msg or "503" in msg or "502" in msg:
                time.sleep(4 * (i + 1))
                continue
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"NDL fetch failed: {str(last)[:160]}")


def iter_rows(datatable: str, **filters) -> Iterator[dict]:
    """Paginate a Sharadar datatable via cursor. Returns dict rows (col->value).

    NOTE: param is `datatable` (not `table`) because Sharadar's TICKERS endpoint takes a FILTER named `table`
    (e.g. table=SF1) — a positional param named `table` would collide with that kwarg.
    """
    params = {k: v for k, v in filters.items() if v is not None}
    params["api_key"] = _key()
    cursor = None
    while True:
        q = dict(params)
        if cursor:
            q["qopts.cursor_id"] = cursor
        d = _get(f"{BASE}/{datatable}.json?" + urllib.parse.urlencode(q))
        dt = d.get("datatable") or {}
        cols = [c["name"] for c in dt.get("columns", [])]
        for row in dt.get("data", []):
            yield dict(zip(cols, row))
        cursor = (d.get("meta") or {}).get("next_cursor_id")
        if not cursor:
            break


# --------------------------------------------------------------------------- #
# Tables (migration-free, research-only — mirrors polygon_flatfile pattern)     #
# --------------------------------------------------------------------------- #
def ensure_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS sharadar_tickers (
          ticker TEXT PRIMARY KEY, permaticker BIGINT, name TEXT, exchange TEXT, category TEXT,
          sector TEXT, industry TEXT, siccode TEXT, scalemarketcap TEXT, currency TEXT, location TEXT,
          isdelisted BOOLEAN, firstpricedate DATE, lastpricedate DATE, firstquarter DATE, lastquarter DATE,
          updated_at TIMESTAMPTZ DEFAULT now())"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_shar_tick_sector ON sharadar_tickers(sector)"))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS sharadar_sep (
          ticker TEXT NOT NULL, date DATE NOT NULL, open REAL, high REAL, low REAL, close REAL,
          closeadj REAL, closeunadj REAL, volume BIGINT, dividends REAL, lastupdated DATE,
          PRIMARY KEY (ticker, date))"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_shar_sep_date ON sharadar_sep(date)"))
    cols = ",\n".join(f"          {c} REAL" for c in SF1_NUM)
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS sharadar_sf1 (
          ticker TEXT NOT NULL, dimension TEXT NOT NULL, datekey DATE NOT NULL,
          calendardate DATE, reportperiod DATE, lastupdated DATE,
{cols},
          PRIMARY KEY (ticker, dimension, datekey))"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_shar_sf1_datekey ON sharadar_sf1(datekey)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_shar_sf1_tkr ON sharadar_sf1(ticker, datekey)"))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS sharadar_ingest_log (
          table_name TEXT, chunk TEXT, rows_written INTEGER, ingested_at TIMESTAMPTZ DEFAULT now(),
          PRIMARY KEY (table_name, chunk))"""))
    conn.commit()


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _d(v):
    return (str(v)[:10] or None) if v else None


def _copy_upsert(raw_conn, stage_ddl: str, target: str, collist: str, conflict: str, buf: io.StringIO) -> int:
    cur = raw_conn.cursor()
    cur.execute(f"CREATE TEMP TABLE _stage ({stage_ddl}) ON COMMIT DROP")
    buf.seek(0)
    cur.copy_expert(f"COPY _stage ({collist}) FROM STDIN WITH (FORMAT csv)", buf)
    cur.execute(f"INSERT INTO {target} ({collist}) SELECT {collist} FROM _stage "
                f"ON CONFLICT ({conflict}) DO NOTHING")
    n = cur.rowcount
    cur.execute("DROP TABLE IF EXISTS _stage")
    raw_conn.commit()
    cur.close()
    return n


def _csv_val(x) -> str:
    if x is None:
        return ""
    s = str(x)
    return ('"' + s.replace('"', '""') + '"') if ("," in s or '"' in s or "\n" in s) else s


# --------------------------------------------------------------------------- #
# Ingest: tickers (universe + PIT sector, survivorship-free)                    #
# --------------------------------------------------------------------------- #
def ingest_tickers() -> dict[str, Any]:
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
    raw = eng.raw_connection()
    cur = raw.cursor()
    n = 0
    for r in iter_rows("TICKERS", table="SF1"):   # table=SF1 -> equities universe metadata
        cur.execute("""INSERT INTO sharadar_tickers
            (ticker,permaticker,name,exchange,category,sector,industry,siccode,scalemarketcap,currency,
             location,isdelisted,firstpricedate,lastpricedate,firstquarter,lastquarter,updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
            ON CONFLICT (ticker) DO UPDATE SET sector=EXCLUDED.sector, industry=EXCLUDED.industry,
              isdelisted=EXCLUDED.isdelisted, lastpricedate=EXCLUDED.lastpricedate, updated_at=now()""",
            (r.get("ticker"), r.get("permaticker"), (r.get("name") or "")[:200], r.get("exchange"),
             r.get("category"), r.get("sector"), r.get("industry"), r.get("siccode"),
             r.get("scalemarketcap"), r.get("currency"), (r.get("location") or "")[:120],
             str(r.get("isdelisted")).upper() in ("Y", "TRUE", "1"),
             _d(r.get("firstpricedate")), _d(r.get("lastpricedate")),
             _d(r.get("firstquarter")), _d(r.get("lastquarter"))))
        n += 1
        if n % 2000 == 0:
            raw.commit()
    raw.commit()
    cur.close()
    raw.close()
    return {"ok": True, "table": "sharadar_tickers", "rows": n}


# --------------------------------------------------------------------------- #
# Ingest: SF1 fundamentals (PIT via datekey, as-reported dims only)             #
# --------------------------------------------------------------------------- #
def ingest_sf1(*, dims=AS_REPORTED_DIMS, datekey_gte: str | None = None) -> dict[str, Any]:
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
    raw = eng.raw_connection()
    stage_cols = "ticker,dimension,datekey,calendardate,reportperiod,lastupdated," + ",".join(SF1_NUM)
    stage_ddl = ("ticker TEXT,dimension TEXT,datekey DATE,calendardate DATE,reportperiod DATE,lastupdated DATE,"
                 + ",".join(f"{c} REAL" for c in SF1_NUM))
    total = 0
    for dim in dims:                                  # chunk by dimension (keeps each stream bounded)
        buf = io.StringIO()
        rows = 0
        for r in iter_rows("SF1", dimension=dim, **({"datekey.gte": datekey_gte} if datekey_gte else {})):
            vals = [r.get("ticker"), dim, _d(r.get("datekey")), _d(r.get("calendardate")),
                    _d(r.get("reportperiod")), _d(r.get("lastupdated"))] + [_f(r.get(c)) for c in SF1_NUM]
            if not vals[0] or not vals[2]:            # need ticker + datekey (the PIT key)
                continue
            buf.write(",".join(_csv_val(v) for v in vals) + "\n")
            rows += 1
            if rows % 50000 == 0:
                total += _copy_upsert(raw, stage_ddl, "sharadar_sf1", stage_cols, "ticker,dimension,datekey", buf)
                buf = io.StringIO()
                _progress("sf1", f"{dim} rows={total}")
        if rows % 50000:
            total += _copy_upsert(raw, stage_ddl, "sharadar_sf1", stage_cols, "ticker,dimension,datekey", buf)
    raw.close()
    return {"ok": True, "table": "sharadar_sf1", "rows": total, "dims": list(dims)}


# --------------------------------------------------------------------------- #
# Ingest: SEP prices (survivorship-free, year-chunked, resumable)               #
# --------------------------------------------------------------------------- #
def ingest_sep(*, start: int = 1998, end: int | None = None) -> dict[str, Any]:
    end = end or date.today().year
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
        done = {r[0] for r in conn.execute(text(
            "SELECT chunk FROM sharadar_ingest_log WHERE table_name='sharadar_sep'")).fetchall()}
    raw = eng.raw_connection()
    stage_cols = "ticker,date,open,high,low,close,closeadj,closeunadj,volume,dividends,lastupdated"
    stage_ddl = ("ticker TEXT,date DATE,open REAL,high REAL,low REAL,close REAL,closeadj REAL,"
                 "closeunadj REAL,volume BIGINT,dividends REAL,lastupdated DATE")
    total = 0
    this_year = date.today().year
    for yr in range(start, end + 1):
        chunk = str(yr)
        # The resume chunk is a YEAR, so once the CURRENT year is logged the panel freezes at
        # whatever date that first run reached and every later run skips it. Observed 2026-07-31:
        # the log said 2026 was done, the panel ended 2026-07-17, and `--sep --start 2026` returned
        # rows=0 — silently, with ok=true. Completed years are immutable and may skip; the current
        # year must always re-fetch.
        if chunk in done and yr < this_year:
            continue
        buf = io.StringIO()
        rows = 0
        for r in iter_rows("SEP", **{"date.gte": f"{yr}-01-01", "date.lte": f"{yr}-12-31"}):
            vals = [r.get("ticker"), _d(r.get("date")), _f(r.get("open")), _f(r.get("high")),
                    _f(r.get("low")), _f(r.get("close")), _f(r.get("closeadj")), _f(r.get("closeunadj")),
                    int(r["volume"]) if r.get("volume") not in (None, "") else None,
                    _f(r.get("dividends")), _d(r.get("lastupdated"))]
            if not vals[0] or not vals[1]:
                continue
            buf.write(",".join(_csv_val(v) for v in vals) + "\n")
            rows += 1
            if rows % 100000 == 0:
                total += _copy_upsert(raw, stage_ddl, "sharadar_sep", stage_cols, "ticker,date", buf)
                buf = io.StringIO()
        if rows % 100000:
            total += _copy_upsert(raw, stage_ddl, "sharadar_sep", stage_cols, "ticker,date", buf)
        cur = raw.cursor()
        cur.execute("INSERT INTO sharadar_ingest_log (table_name,chunk,rows_written) VALUES "
                    "('sharadar_sep',%s,%s) ON CONFLICT (table_name,chunk) DO UPDATE SET rows_written=EXCLUDED.rows_written",
                    (chunk, rows))
        raw.commit()
        cur.close()
        _progress("sep", f"year={yr} rows={total}")
    raw.close()
    return {"ok": True, "table": "sharadar_sep", "rows": total, "years": f"{start}..{end}"}


def refresh_sep_recent(*, days_back: int = 10) -> dict[str, Any]:
    """Pull only the RECENT tail of SEP so the equity panel can be kept current daily.

    WHY NOT `ingest_sep`. That function chunks by calendar YEAR, so a daily call would re-download
    ~5M rows of the current year every run — unusable on a throttled worker, and pointless when the
    panel is only a few days behind.

    WHY THIS EXISTS AT ALL. `book_price_refresh` deliberately excludes equities, because the mark
    layer prices them from `sharadar_sep` rather than `market_price_daily`. That was correct as far
    as it went and left a hole: NOTHING refreshed the equity panel. It sat 4 days stale while the
    three equity arbitration tracks — the flagship books — were anchored beyond its last date, so
    every one of their marks was zero by construction.

    Deliberately does NOT write `sharadar_ingest_log`: that log is the YEAR-chunk resume marker for
    full-history backfills, and stamping a year as done from a 10-day pull would make a later real
    backfill skip it. Separate jobs, separate bookkeeping.

    Never raises.
    """
    out: dict[str, Any] = {"ok": False, "rows": 0}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            ensure_tables(conn)
            last = conn.execute(text("SELECT max(date) FROM sharadar_sep")).scalar()
        start = (date.fromisoformat(str(last)[:10]) - timedelta(days=int(days_back))
                 if last else date.today() - timedelta(days=int(days_back)))
        today = date.today()
        out["from"], out["to"], out["previous_last"] = start.isoformat(), today.isoformat(), str(last)[:10] if last else None
        if start > today:
            out.update(ok=True, skipped="panel_ahead_of_today")
            return out

        raw = eng.raw_connection()
        stage_cols = "ticker,date,open,high,low,close,closeadj,closeunadj,volume,dividends,lastupdated"
        stage_ddl = ("ticker TEXT,date DATE,open REAL,high REAL,low REAL,close REAL,closeadj REAL,"
                     "closeunadj REAL,volume BIGINT,dividends REAL,lastupdated DATE")
        buf, rows, total = io.StringIO(), 0, 0
        for r in iter_rows("SEP", **{"date.gte": start.isoformat(), "date.lte": today.isoformat()}):
            vals = [r.get("ticker"), _d(r.get("date")), _f(r.get("open")), _f(r.get("high")),
                    _f(r.get("low")), _f(r.get("close")), _f(r.get("closeadj")),
                    _f(r.get("closeunadj")),
                    int(r["volume"]) if r.get("volume") not in (None, "") else None,
                    _f(r.get("dividends")), _d(r.get("lastupdated"))]
            if not vals[0] or not vals[1]:
                continue
            buf.write(",".join(_csv_val(v) for v in vals) + "\n")
            rows += 1
            if rows % 100000 == 0:
                total += _copy_upsert(raw, stage_ddl, "sharadar_sep", stage_cols, "ticker,date", buf)
                buf = io.StringIO()
        if rows % 100000:
            total += _copy_upsert(raw, stage_ddl, "sharadar_sep", stage_cols, "ticker,date", buf)
        raw.close()

        with eng.connect() as conn:
            now_last = conn.execute(text("SELECT max(date) FROM sharadar_sep")).scalar()
        out.update(ok=True, rows=total, new_last=str(now_last)[:10] if now_last else None)
        _progress("sep_recent", f"{start}..{today} rows={total}")
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("refresh_sep_recent failed: %s", e)
        out["error"] = str(e)[:200]
        return out


def _progress(tag: str, msg: str) -> None:
    log.info("sharadar %s: %s", tag, msg)
    try:
        open(f"/tmp/sharadar_{tag}.progress", "w").write(msg)
    except Exception:
        pass


def smoke(ticker: str = "AAPL") -> dict[str, Any]:
    """Verify wiring end-to-end on one ticker once a key exists — no DB writes."""
    out: dict[str, Any] = {"ticker": ticker}
    try:
        tk = next(iter_rows("TICKERS", table="SF1", ticker=ticker), None)
        out["tickers"] = {k: tk.get(k) for k in ("ticker", "sector", "industry", "isdelisted",
                                                 "firstpricedate", "lastpricedate")} if tk else None
        sep = list(iter_rows("SEP", ticker=ticker, **{"date.gte": "1998-01-01", "date.lte": "1998-03-31"}))
        out["sep_1998Q1_bars"] = len(sep)
        out["sep_sample"] = sep[0] if sep else None
        sf1 = list(iter_rows("SF1", ticker=ticker, dimension="ARQ", **{"datekey.lte": "2010-01-01"}))
        out["sf1_ARQ_before_2010"] = len(sf1)
        out["sf1_sample_keys"] = {k: sf1[-1].get(k) for k in ("datekey", "calendardate", "revenue", "eps",
                                                              "marketcap", "pe", "ev", "ebitda")} if sf1 else None
        # survivorship proof: a delisted name
        leh = list(iter_rows("SEP", ticker="LEH", **{"date.gte": "2008-06-01", "date.lte": "2008-06-30"}))
        out["delisted_LEH_2008_bars"] = len(leh)
        out["ok"] = True
    except Exception as e:
        out["ok"] = False
        out["error"] = str(e)[:200]
    return out


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--tickers", action="store_true")
    ap.add_argument("--sf1", action="store_true")
    ap.add_argument("--sep", action="store_true")
    ap.add_argument("--start", type=int, default=1998)
    ap.add_argument("--datekey-gte", default=None)
    a = ap.parse_args()
    if a.smoke:
        print(json.dumps(smoke(), indent=2, default=str))
    if a.tickers:
        print(json.dumps(ingest_tickers(), default=str))
    if a.sf1:
        print(json.dumps(ingest_sf1(datekey_gte=a.datekey_gte), default=str))
    if a.sep:
        print(json.dumps(ingest_sep(start=a.start), default=str))
