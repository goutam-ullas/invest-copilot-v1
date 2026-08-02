# app/evals/book_price_refresh.py
"""Keep the price panel current for every instrument a sealed book depends on.

WHY THIS IS NOT A SCHEDULER JOB. `job_price_history_refresh` exists in the scheduler and the prod
scheduler is deliberately OFF (`ENABLE_SCHEDULER=False`) pre-launch. So nothing refreshed these, and
that is not a bug in the job — it is a missing dependency in the only process that DOES run daily.
Five books drifted unmarkable while the ledger looked healthy, because the marking layer's inputs
rotted silently underneath it. A daily mark whose price feed is 72 days stale is not a mark.

THE FAILURE WAS THREE DIFFERENT BUGS WEARING ONE SYMPTOM, which is why this refreshes BOTH columns:

  * `close_tr` never populated -- SHY had 6,474 rows to 2026-07-27 and ZERO close_tr. The mark layer
    prices ETFs off close_tr, so a fully-covered symbol was invisible to it.
  * price rows STOP -- DBA/EEM/EFA/UUP/VNQ ended 2026-07-22, DBMF/MTUM 2026-05-22. `close_tr`
    backfill cannot fix this: it only UPDATEs existing rows and never inserts a date.
  * never ingested at all -- TAIL had no rows, so there was nothing to update or adjust.

DISCIPLINE. Per-symbol refuse-and-log: one dead feed must never abort the run, because that would
trade five unmarkable books for fifty. Nothing falls back to `close` when `close_tr` is unavailable —
a silent fallback reintroduces the dividend-blindness that column exists to fix, minus the tell.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger(__name__)

# A symbol is STALE only when it has no price inside the window the MARK LAYER itself accepts
# (`daily_marks.PRICE_WINDOW_DAYS`, default 10). Anything fresher already marks fine, so refreshing it
# is pure vendor traffic for no change in outcome.
#
# This is deliberately tied to the consumer's tolerance rather than picked independently. At an
# arbitrary 3 days, 157 of 158 ETFs reported stale — the whole panel — because normal weekend and
# settlement lag exceeded the threshold. The number that matters is not "how old is this price" but
# "is it too old for the thing that reads it".
def _default_stale_days() -> int:
    try:
        from .daily_marks import PRICE_WINDOW_DAYS
        return int(PRICE_WINDOW_DAYS)
    except Exception:  # noqa: BLE001
        return 10


STALE_AFTER_DAYS = _default_stale_days()

# Sanity bounds carried over from `backfill_close_tr` — dividend adjustment can only LIFT historical
# prices, and adjusted must agree with raw at the most recent date.
MAX_EARLY_RATIO = 1.05
LATE_TOL = 0.02
MIN_COMMON_DATES = 100

FETCH_START = "1998-01-01"


def book_symbols(conn, *, region: str = "us") -> list[str]:
    """The instruments this refresher is actually responsible for: book holdings that the mark layer
    prices from `market_price_daily.close_tr`.

    MIRRORS `daily_marks._prices_asof` RATHER THAN APPROXIMATING IT. That function reads `sharadar_sep`
    first and falls back to `close_tr` only for symbols OUTSIDE it, so equities are not this layer's
    job. The first version of this function returned every book holding and reported 5,271 of 5,273
    as stale — it would have hammered the vendor with thousands of daily fetches for names whose
    prices come from somewhere else entirely. Excluded:

      * anything present in `sharadar_sep`  -- priced from the equity panel
      * `@SYM` futures                      -- deliberately priced from `close` (no dividends)
      * `FX_` legs                          -- settled through the FX forward hook
    """
    from sqlalchemy import text
    rows = conn.execute(text(
        "SELECT DISTINCT symbol FROM paper_book_positions WHERE region=:r"), {"r": region}).fetchall()
    held = sorted(str(r[0]).upper() for r in rows
                  if r[0] and not str(r[0]).startswith(("@", "FX_")))
    if not held:
        return []
    from sqlalchemy import bindparam
    q = text("SELECT DISTINCT ticker FROM sharadar_sep WHERE ticker IN :t").bindparams(
        bindparam("t", expanding=True))
    equities = {str(r[0]).upper() for r in conn.execute(q, {"t": held}).fetchall()}
    return [s for s in held if s not in equities]


def stale_symbols(conn, symbols, *, as_of: str | None = None,
                  max_age_days: int = STALE_AFTER_DAYS) -> list[str]:
    """Symbols whose newest priced row is older than `max_age_days`, or absent entirely."""
    from sqlalchemy import bindparam, text
    if not symbols:
        return []
    ref = date.fromisoformat(as_of) if as_of else date.today()
    cutoff = (ref - timedelta(days=max_age_days)).isoformat()
    q = text("SELECT symbol, max(substr(CAST(ts AS text),1,10)) FROM market_price_daily "
             "WHERE symbol IN :s AND region='us' AND close IS NOT NULL "
             "GROUP BY symbol").bindparams(bindparam("s", expanding=True))
    have = {str(r[0]).upper(): str(r[1])[:10] for r in conn.execute(q, {"s": list(symbols)}).fetchall()}
    return sorted(s for s in symbols if have.get(s, "0000-00-00") < cutoff)


def _refresh_one(eng, sym: str) -> dict:
    """Extend the panel for one symbol AND set its total-return column. Never raises."""
    from sqlalchemy import text
    try:
        import yfinance as yf

        from ..data.market_data import _upsert_history_rows
        from scripts.backfill_price_history_deep import _fetch_yf_closes
    except Exception as e:  # noqa: BLE001
        return {"symbol": sym, "ok": False, "reason": f"import_failed: {str(e)[:80]}"}

    today = date.today().isoformat()
    out = {"symbol": sym, "ok": False, "rows_upserted": 0, "close_tr_rows": 0}

    # INCREMENTAL. A daily job cannot re-download 28 years of history for 124 symbols — the one-off
    # backfill of 15 symbols took ~10 minutes, so the full-history path would make the daily run
    # hours long and hammer the vendor for data already held. Fetch from shortly before the newest
    # row we have; fall back to full history only when the symbol is genuinely new.
    try:
        with eng.connect() as c:
            newest = c.execute(text(
                "SELECT max(substr(CAST(ts AS text),1,10)) FROM market_price_daily "
                "WHERE symbol=:s AND region='us' AND close IS NOT NULL"), {"s": sym}).scalar()
    except Exception:  # noqa: BLE001
        newest = None
    if newest:
        start = (date.fromisoformat(str(newest)[:10]) - timedelta(days=7)).isoformat()
        out["mode"] = "incremental"
    else:
        start = FETCH_START
        out["mode"] = "full_history"

    # 1) extend the raw panel -- this is the step `backfill_close_tr` structurally cannot do
    try:
        rows = _fetch_yf_closes(sym, start, today)
        out["rows_upserted"] = _upsert_history_rows(sym, "us", "yfinance", rows) if rows else 0
        if not rows:
            out["reason"] = "no_data_from_vendor"
            return out
    except Exception as e:  # noqa: BLE001
        out["reason"] = f"fetch_failed: {str(e)[:80]}"
        return out

    # 2) total-return column, with the same verification the backfill script applies
    try:
        df = yf.download(sym, start=start, auto_adjust=True, progress=False, threads=False)
        if df is None or df.empty:
            out["reason"] = "no_adjusted_data"
            return out
        col = df["Close"]
        if hasattr(col, "columns"):
            col = col[sym] if sym in col.columns else col.iloc[:, 0]
        adj = {d.date().isoformat(): float(v) for d, v in col.items() if v == v}
        with eng.connect() as c:
            raw = {str(r[0])[:10]: float(r[1]) for r in c.execute(text(
                "SELECT substr(CAST(ts AS text),1,10), close FROM market_price_daily "
                "WHERE symbol=:s AND region='us' AND close IS NOT NULL"), {"s": sym}).fetchall()}
        common = sorted(set(adj) & set(raw))
        # The 100-date minimum is a FULL-HISTORY guard: it exists so a symbol with almost no overlap
        # cannot be adjusted on nothing. An incremental window legitimately has only a few dates, so
        # applying it there would refuse every incremental refresh.
        min_common = MIN_COMMON_DATES if out["mode"] == "full_history" else 1
        if len(common) < min_common:
            out["reason"] = f"only_{len(common)}_common_dates"
            return out
        late = common[-1]
        r_late = adj[late] / raw[late] if raw[late] else 0
        # The EARLY-ratio check (adjustment can only lift historical prices) needs real history and
        # is meaningless over a one-week window, so it is applied only on the full-history path. The
        # late check — adjusted must agree with raw at the most recent date — holds in both.
        r_early = None
        if out["mode"] == "full_history":
            early = common[0]
            r_early = adj[early] / raw[early] if raw[early] else 0
        if (r_early is not None and r_early > MAX_EARLY_RATIO) or abs(r_late - 1.0) > LATE_TOL:
            # REFUSE rather than write a series we cannot vouch for.
            out["reason"] = f"sanity_fail early={r_early} late={r_late:.3f}"
            return out
        # KNOWN LIMITATION, recorded rather than hidden: a newly-paid dividend re-bases the WHOLE
        # adjusted series, so close_tr rows written on an earlier pull drift slightly against a fresh
        # full-history pull. Both are anchored to the present, so recent dates agree and daily marks
        # are unaffected; a long-horizon return computed across a dividend would be marginally off.
        # Periodic full-history re-runs of scripts/backfill_close_tr.py re-base the panel.
        params = [{"v": adj[d], "s": sym, "d": d} for d in common]
        with eng.connect() as c:
            for i in range(0, len(params), 2000):
                c.execute(text("UPDATE market_price_daily SET close_tr=:v "
                               "WHERE symbol=:s AND region='us' "
                               "AND substr(CAST(ts AS text),1,10)=:d"), params[i:i + 2000])
            c.commit()
        out["close_tr_rows"] = len(common)
        out["ok"] = True
        return out
    except Exception as e:  # noqa: BLE001
        out["reason"] = f"close_tr_failed: {str(e)[:80]}"
        return out


def refresh_book_prices(*, region: str = "us", as_of: str | None = None,
                        max_age_days: int = STALE_AFTER_DAYS,
                        symbols: list[str] | None = None, limit: int | None = None) -> dict:
    """Refresh every stale instrument the sealed books depend on. Returns {"ok", ...}. Never raises."""
    out = {"ok": True, "checked": 0, "stale": 0, "refreshed": 0,
           "refused": [], "started_at": datetime.now(timezone.utc).isoformat()}
    try:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            syms = [s.upper() for s in symbols] if symbols else book_symbols(c, region=region)
            out["checked"] = len(syms)
            stale = stale_symbols(c, syms, as_of=as_of, max_age_days=max_age_days)
        out["stale"] = len(stale)
        if limit:
            stale = stale[:limit]
        for s in stale:
            r = _refresh_one(eng, s)
            if r.get("ok"):
                out["refreshed"] += 1
            else:
                # NAMED refusal. "2 symbols failed" is not actionable; the tickers are.
                out["refused"].append({"symbol": s, "reason": r.get("reason", "unknown")})
    except Exception as e:  # noqa: BLE001
        log.warning("refresh_book_prices failed: %s", e)
        out["ok"] = False
        out["error"] = str(e)[:200]
    return out
