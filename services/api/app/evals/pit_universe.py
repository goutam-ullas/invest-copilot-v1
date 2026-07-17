# app/evals/pit_universe.py
"""PIT universe + SIC->sector labels for the survivorship-free flat-file panel (research only).

THE PROBLEM THIS SOLVES: `pit_price_daily` (from polygon_flatfile) is survivorship-free — it holds every name
that traded on each day, including those later delisted/acquired. But our sector labels come from
`screen_results`, which only covers TODAY's ~1240 survivors. Without sector labels for the delisted names, a
survivorship-free panel is useless for WITHIN-SECTOR tests (we'd silently fall back to survivors again).

FIX: Polygon `/v3/reference/tickers` IS entitled (verified), paginates 1000/call, supports active=false, and
carries `sic_code`. ~15-25 calls covers the whole universe incl. delisted names. SIC -> sector via the standard
SIC division/major-group ranges below (deterministic, no LLM).

IMPORTANT — CONSISTENCY: use SIC-derived sectors for the WHOLE pit panel. Do NOT mix SIC sectors (delisted) with
screen_results/FMP sectors (survivors) in one test: the taxonomies differ and the mix would correlate with
survival, silently re-introducing the exact bias this panel exists to remove.

PIT UNIVERSE is derived FROM THE PANEL: a ticker with a bar on day D was listed and trading on D. So
`universe_asof(anchor)` = names with recent bars + liquidity as of that anchor. Survivorship-free by
construction; no list/delist table required.

    python -m app.evals.pit_universe --refresh-reference
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.parse
import urllib.request
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..db import get_engine

log = logging.getLogger(__name__)

_BASE = "https://api.polygon.io"

# --- SIC -> sector (standard SIC divisions / major groups, mapped to our 11-sector GICS-ish taxonomy) ----
# Ordered, first match wins. Ranges are inclusive.
_SIC_RANGES: list[tuple[int, int, str]] = [
    (100, 999, "Consumer Defensive"),        # agriculture
    (1000, 1099, "Basic Materials"),         # metal mining
    (1200, 1299, "Energy"),                  # coal
    (1300, 1399, "Energy"),                  # oil & gas extraction
    (1400, 1499, "Basic Materials"),         # nonmetallic minerals
    (1500, 1799, "Industrials"),             # construction
    (2000, 2199, "Consumer Defensive"),      # food, tobacco
    (2200, 2399, "Consumer Cyclical"),       # textiles, apparel
    (2400, 2599, "Industrials"),             # lumber, furniture
    (2600, 2699, "Basic Materials"),         # paper
    (2700, 2799, "Communication Services"),  # publishing
    (2800, 2829, "Basic Materials"),         # chemicals
    (2830, 2836, "Healthcare"),              # drugs / biologics
    (2840, 2899, "Basic Materials"),         # soaps/specialty chem
    (2900, 2999, "Energy"),                  # petroleum refining
    (3000, 3199, "Consumer Cyclical"),       # rubber, leather
    (3200, 3299, "Basic Materials"),         # stone/clay/glass
    (3300, 3399, "Basic Materials"),         # primary metal
    (3400, 3499, "Industrials"),             # fabricated metal
    (3500, 3569, "Industrials"),             # machinery
    (3570, 3579, "Technology"),              # computers
    (3580, 3599, "Industrials"),
    (3600, 3639, "Technology"),              # electronics
    (3640, 3669, "Technology"),
    (3670, 3679, "Technology"),              # semiconductors
    (3680, 3699, "Technology"),
    (3700, 3710, "Industrials"),
    (3711, 3716, "Consumer Cyclical"),       # motor vehicles
    (3720, 3729, "Industrials"),             # aerospace
    (3730, 3799, "Industrials"),
    (3800, 3826, "Technology"),              # instruments
    (3827, 3851, "Healthcare"),              # medical instruments/devices
    (3860, 3899, "Consumer Cyclical"),
    (3900, 3999, "Consumer Cyclical"),
    (4000, 4499, "Industrials"),             # transportation
    (4500, 4599, "Industrials"),             # air transport
    (4600, 4799, "Industrials"),
    (4800, 4899, "Communication Services"),  # communications
    (4900, 4999, "Utilities"),               # utilities
    (5000, 5199, "Industrials"),             # wholesale
    (5200, 5399, "Consumer Cyclical"),       # retail
    (5400, 5499, "Consumer Defensive"),      # food stores
    (5500, 5599, "Consumer Cyclical"),
    (5600, 5799, "Consumer Cyclical"),
    (5800, 5899, "Consumer Cyclical"),       # restaurants
    (5900, 5912, "Consumer Cyclical"),
    (5912, 5912, "Healthcare"),              # drug stores
    (5913, 5999, "Consumer Cyclical"),
    (6000, 6199, "Financial Services"),      # banks/credit
    (6200, 6299, "Financial Services"),      # brokers/exchanges
    (6300, 6411, "Financial Services"),      # insurance
    (6500, 6553, "Real Estate"),             # real estate
    (6798, 6798, "Real Estate"),             # REITs
    (6770, 6799, "Financial Services"),      # blank checks/holding
    (6000, 6799, "Financial Services"),      # catch-all finance
    (7000, 7099, "Consumer Cyclical"),       # hotels
    (7200, 7299, "Consumer Cyclical"),       # personal services
    (7310, 7319, "Communication Services"),  # advertising
    (7320, 7369, "Industrials"),             # business services (staffing, rental, credit reporting)
    (7370, 7379, "Technology"),              # software / data processing
    (7380, 7399, "Industrials"),
    (7400, 7599, "Consumer Cyclical"),       # services, auto repair
    (7600, 7799, "Industrials"),             # repair services
    (7800, 7999, "Communication Services"),  # entertainment
    (8000, 8099, "Healthcare"),              # health services
    (8200, 8299, "Consumer Defensive"),      # education
    (8300, 8399, "Healthcare"),
    (8700, 8799, "Industrials"),             # engineering/research
    (9000, 9999, "Industrials"),
]


def sic_to_sector(sic: Any) -> str | None:
    try:
        s = int(str(sic).strip()[:4])
    except (TypeError, ValueError):
        return None
    for lo, hi, sec in _SIC_RANGES:
        if lo <= s <= hi:
            return sec
    return None


def ensure_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS pit_ticker_reference (
          symbol        TEXT PRIMARY KEY,
          name          TEXT,
          sic_code      TEXT,
          sector        TEXT,
          ticker_type   TEXT,
          active        BOOLEAN,
          list_date     DATE,
          delisted_utc  DATE,
          exchange      TEXT,
          updated_at    TIMESTAMPTZ DEFAULT now()
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_pit_ref_sector ON pit_ticker_reference(sector)"))
    conn.commit()


def _get(url: str, tries: int = 4) -> dict:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    log.warning("reference fetch failed: %s", str(last)[:140])
    return {}


def refresh_reference(*, active: bool | None = None, max_pages: int = 400) -> dict[str, Any]:
    """Page /v3/reference/tickers (active AND inactive) -> pit_ticker_reference with SIC->sector."""
    key = (settings.POLYGON_API_KEY or "").strip()
    if not key:
        return {"ok": False, "error": "no POLYGON_API_KEY"}
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
    written, pages, no_sic = 0, 0, 0
    states = [True, False] if active is None else [active]
    raw = eng.raw_connection()
    cur = raw.cursor()
    for act in states:
        q = {"market": "stocks", "limit": "1000", "active": "true" if act else "false", "apiKey": key}
        url = f"{_BASE}/v3/reference/tickers?{urllib.parse.urlencode(q)}"
        while url and pages < max_pages:
            d = _get(url)
            res = d.get("results") or []
            if not res:
                break
            rows = []
            for t in res:
                sym = (t.get("ticker") or "").strip().upper()
                if not sym:
                    continue
                sic = t.get("sic_code")
                sec = sic_to_sector(sic)
                if sec is None:
                    no_sic += 1
                rows.append((sym, (t.get("name") or "")[:200], str(sic) if sic else None, sec,
                             t.get("type"), bool(t.get("active")),
                             (t.get("list_date") or None), (t.get("delisted_utc") or None)[:10]
                             if t.get("delisted_utc") else None, t.get("primary_exchange")))
            cur.executemany("""
                INSERT INTO pit_ticker_reference
                  (symbol,name,sic_code,sector,ticker_type,active,list_date,delisted_utc,exchange,updated_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
                ON CONFLICT (symbol) DO UPDATE SET
                  name=EXCLUDED.name, sic_code=EXCLUDED.sic_code, sector=EXCLUDED.sector,
                  ticker_type=EXCLUDED.ticker_type, active=EXCLUDED.active, list_date=EXCLUDED.list_date,
                  delisted_utc=EXCLUDED.delisted_utc, exchange=EXCLUDED.exchange, updated_at=now()
            """, rows)
            raw.commit()
            written += len(rows)
            pages += 1
            nxt = d.get("next_url")
            url = f"{nxt}&apiKey={key}" if nxt else None
            try:
                open("/tmp/pit_ref_progress.txt", "w").write(f"pages={pages} written={written}")
            except Exception:
                pass
    cur.close()
    raw.close()
    return {"ok": True, "pages": pages, "written": written, "rows_without_sector": no_sic}


def _details(sym: str, key: str, as_of: str | None) -> dict:
    """Ticker DETAILS. `as_of` is REQUIRED for delisted names: without a date they 404 (verified: TWTR/SIVB/
    ATVI/VMW all 404 bare, but resolve with date=<a day they traded>). The LIST endpoint does NOT carry
    sic_code — only DETAILS does — which is why this second pass exists."""
    u = f"{_BASE}/v3/reference/tickers/{urllib.parse.quote(sym)}?apiKey={key}"
    if as_of:
        u += f"&date={as_of}"
    for i in range(3):
        try:
            with urllib.request.urlopen(u, timeout=25) as r:
                return json.loads(r.read().decode()).get("results") or {}
        except Exception as e:
            msg = str(e)
            if "404" in msg:
                return {}
            if "429" in msg:
                time.sleep(2.0 * (i + 1))
                continue
            time.sleep(0.6 * (i + 1))
    return {}


def backfill_sic(*, workers: int = 8, limit: int | None = None, batch: int = 500) -> dict[str, Any]:
    """Fill sic_code/sector for every panel symbol still lacking a sector, using DETAILS?date=<last traded>.

    Uses each symbol's LAST TRADED DAY from the panel itself as the as-of date, which is exactly what makes
    delisted names resolvable. Without this the pass would 404 on every delisted name and we'd silently rebuild
    a survivors-only sector map — reintroducing the bias the panel exists to remove.
    """
    from concurrent.futures import ThreadPoolExecutor
    key = (settings.POLYGON_API_KEY or "").strip()
    if not key:
        return {"ok": False, "error": "no POLYGON_API_KEY"}
    eng = get_engine()
    with eng.connect() as conn:
        ensure_tables(conn)
        # COMMON STOCK ONLY. The panel's 16,650 symbols are 7,589 CS + 5,581 ETF + UNIT/PFD/ADRC/FUND/WARRANT;
        # non-CS instruments have no SIC by construction, so querying them just burns calls and depresses the
        # apparent resolve rate. An equity within-sector study wants CS anyway.
        rows = conn.execute(text("""
            SELECT p.symbol, max(p.ts)::text AS last_ts
              FROM pit_price_daily p
              JOIN pit_ticker_reference r ON r.symbol = p.symbol
             WHERE r.ticker_type = 'CS' AND r.sector IS NULL
             GROUP BY p.symbol
             ORDER BY p.symbol
        """)).fetchall()
    todo = [(str(r[0]), str(r[1])) for r in rows]
    if limit:
        todo = todo[:limit]
    log.info("backfill_sic: %d symbols need a sector", len(todo))

    stats = {"attempted": len(todo), "resolved": 0, "no_sic": 0, "not_found": 0}
    raw = eng.raw_connection()
    cur = raw.cursor()
    try:
        for i in range(0, len(todo), batch):
            chunk = todo[i:i + batch]
            with ThreadPoolExecutor(max_workers=workers) as ex:
                res = list(ex.map(lambda t: (t[0], t[1], _details(t[0], key, t[1])), chunk))
            out = []
            for sym, last_ts, d in res:
                if not d:
                    stats["not_found"] += 1
                    continue
                sic = d.get("sic_code")
                sec = sic_to_sector(sic)
                if sec is None:
                    stats["no_sic"] += 1
                else:
                    stats["resolved"] += 1
                out.append((sym, (d.get("name") or "")[:200], str(sic) if sic else None, sec,
                            d.get("type"), bool(d.get("active")), d.get("list_date") or None,
                            (d.get("delisted_utc") or "")[:10] or None, d.get("primary_exchange")))
            if out:
                cur.executemany("""
                    INSERT INTO pit_ticker_reference
                      (symbol,name,sic_code,sector,ticker_type,active,list_date,delisted_utc,exchange,updated_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
                    ON CONFLICT (symbol) DO UPDATE SET
                      name=COALESCE(EXCLUDED.name, pit_ticker_reference.name),
                      sic_code=COALESCE(EXCLUDED.sic_code, pit_ticker_reference.sic_code),
                      sector=COALESCE(EXCLUDED.sector, pit_ticker_reference.sector),
                      ticker_type=COALESCE(EXCLUDED.ticker_type, pit_ticker_reference.ticker_type),
                      list_date=COALESCE(EXCLUDED.list_date, pit_ticker_reference.list_date),
                      delisted_utc=COALESCE(EXCLUDED.delisted_utc, pit_ticker_reference.delisted_utc),
                      exchange=COALESCE(EXCLUDED.exchange, pit_ticker_reference.exchange),
                      updated_at=now()
                """, out)
                raw.commit()
            try:
                open("/tmp/pit_sic_progress.txt", "w").write(
                    f"{min(i+batch, len(todo))}/{len(todo)} resolved={stats['resolved']} "
                    f"no_sic={stats['no_sic']} notfound={stats['not_found']}")
            except Exception:
                pass
            log.info("… %d/%d resolved=%d", min(i + batch, len(todo)), len(todo), stats["resolved"])
    finally:
        cur.close()
        raw.close()
    return stats


def coverage() -> dict[str, Any]:
    eng = get_engine()
    with eng.connect() as c:
        tot = c.execute(text("SELECT count(*) FROM pit_ticker_reference")).scalar()
        withsec = c.execute(text("SELECT count(*) FROM pit_ticker_reference WHERE sector IS NOT NULL")).scalar()
        inact = c.execute(text("SELECT count(*) FROM pit_ticker_reference WHERE active=false")).scalar()
        # how much of the PRICE panel gets a sector?
        panel = c.execute(text("SELECT count(DISTINCT symbol) FROM pit_price_daily")).scalar() or 0
        matched = c.execute(text("""SELECT count(DISTINCT p.symbol) FROM pit_price_daily p
                                    JOIN pit_ticker_reference r ON r.symbol=p.symbol
                                    WHERE r.sector IS NOT NULL""")).scalar() or 0
        bysec = c.execute(text("""SELECT r.sector, count(DISTINCT p.symbol) FROM pit_price_daily p
                                  JOIN pit_ticker_reference r ON r.symbol=p.symbol
                                  WHERE r.sector IS NOT NULL GROUP BY 1 ORDER BY 2 DESC""")).fetchall()
        return {"reference_rows": tot, "with_sector": withsec, "inactive_rows": inact,
                "panel_symbols": panel, "panel_with_sector": matched,
                "pct_labeled": round(100.0 * matched / panel, 1) if panel else None,
                "by_sector": {r[0]: r[1] for r in bysec}}


def universe_asof(conn, anchor: str, *, lookback_days: int = 10,
                  min_dollar_vol: float = 1_000_000.0) -> dict[str, str]:
    """{symbol: sector} listed+liquid as of `anchor` — survivorship-free BY CONSTRUCTION (a bar on/near the
    anchor proves the name was trading then; delisted names appear for the dates they actually traded)."""
    rows = conn.execute(text("""
        WITH last_bar AS (
          SELECT DISTINCT ON (symbol) symbol, ts, close, volume
            FROM pit_price_daily
           WHERE ts <= :a AND ts >= (:a::date - :lb)
           ORDER BY symbol, ts DESC)
        SELECT b.symbol, r.sector
          FROM last_bar b JOIN pit_ticker_reference r ON r.symbol = b.symbol
         WHERE r.sector IS NOT NULL AND b.close * b.volume >= :mdv
    """), {"a": anchor, "lb": lookback_days, "mdv": min_dollar_vol}).fetchall()
    return {str(r[0]).upper(): r[1] for r in rows}


if __name__ == "__main__":
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-reference", action="store_true")
    a = ap.parse_args()
    if a.refresh_reference:
        print(json.dumps(refresh_reference(), indent=2, default=str))
    print(json.dumps(coverage(), indent=2, default=str))
