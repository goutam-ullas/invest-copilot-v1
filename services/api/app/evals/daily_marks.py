# app/evals/daily_marks.py
"""Mark sealed books to a date — the CONTROL instrument, kept separate from the seal.

THE SEPARATION IS THE POINT. `paper_book_positions.realized_365d` is both the seal and the mark
today, which is why every forward loop in this program runs on a one-year clock: `qv_active:v1` first
reads 2027-07, and the arm-C track cannot be evaluated before 2028-08. That is right for a
CREDIBILITY instrument — a commitment that can be re-read early is not a commitment — but it leaves
no way to see that a book is behaving as expected, or has broken, in between.

So:
  * the SEAL stays write-once, settles at 365d, and is what any published claim rests on;
  * the MARK is daily, revisable, monitoring-only, and **never writes to `paper_book_positions`**.

Nothing here re-optimises or revises history. A mark reads the sealed weights and prices them.

ACTIVE, NOT ABSOLUTE. The books being marked are benchmark-relative: a long-only equity book's
absolute return is market beta (`qv_active:v1` standalone: market beta 1.011, R² 0.835, FF5+MOM alpha
−0.02% at t −0.01). A monitoring surface showing the absolute number would track the market and call
it the strategy. `active_return` is the column that means anything; `book_return` is retained beside
it only so the decomposition is inspectable.

    from .daily_marks import mark_all
    mark_all()                      # every sealed book, to the latest close
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta

from sqlalchemy import bindparam, text

from . import forward_ledger as fl

log = logging.getLogger(__name__)

# How far back to look for the last close on or before a target date (holidays, halts, thin names).
PRICE_WINDOW_DAYS = int(os.getenv("MARK_PRICE_WINDOW_DAYS", "10"))
# Below this share of book weight priced, the mark is REFUSED rather than published at partial
# coverage. A mark computed on 60% of the book is not a small error, it is a different book.
MIN_PRICED_WEIGHT = float(os.getenv("MARK_MIN_PRICED_WEIGHT", "0.80"))


def _last_price_date(conn, symbols) -> str | None:
    """Newest price date available for these symbols, across BOTH panels the mark layer reads.

    Used to detect a book whose anchor sits beyond the data — see the zero-by-construction guard in
    `mark_book`. Returns None when nothing is known, which is deliberately NOT treated as a failure:
    the existing coverage checks below already handle "no prices at all" with a better message.
    """
    from sqlalchemy import bindparam, text
    syms = [s for s in symbols if s]
    if not syms:
        return None
    best = None
    for sql in (
        "SELECT max(CAST(date AS text)) FROM sharadar_sep "
        "WHERE ticker IN :t AND closeadj IS NOT NULL",
        "SELECT max(substr(CAST(ts AS text),1,10)) FROM market_price_daily "
        "WHERE symbol IN :t AND region='us' AND (close_tr IS NOT NULL OR close IS NOT NULL)",
    ):
        try:
            v = conn.execute(text(sql).bindparams(bindparam("t", expanding=True)),
                             {"t": syms}).scalar()
        except Exception:  # noqa: BLE001
            try:
                conn.rollback()
            except Exception:
                pass
            continue
        if v:
            v = str(v)[:10]
            best = v if best is None or v > best else best
    return best


def _prices_asof(conn, symbols, target: str) -> dict:
    """{symbol: close} — the last split+dividend-adjusted close ON OR BEFORE `target`.

    Batched deliberately: the per-symbol helper used at settlement issues one query per name, which
    is fine once a year for one anchor and hopeless for a daily mark over ~3,000 names per book.
    Falls back to `market_price_daily.close_tr` for symbols outside `sharadar_sep` (ETFs), and NEVER
    to `close` — see `price_source`: a split-only close would make an ETF silently dividend-blind."""
    if not symbols:
        return {}
    lo = (datetime.strptime(target, "%Y-%m-%d").date() - timedelta(days=PRICE_WINDOW_DAYS)).isoformat()
    syms = list(symbols)
    out: dict = {}
    best: dict = {}
    try:
        # `IN :t` with an expanding bindparam, NOT `= ANY(:t)`. ANY() is Postgres-only and raises
        # "no such function" on SQLite, where the suite runs — and because the failure is caught
        # below, it would have degraded silently to zero price coverage rather than erroring.
        rows = conn.execute(text(
            "SELECT ticker, CAST(date AS text), closeadj FROM sharadar_sep "
            "WHERE ticker IN :t AND date >= :lo AND date <= :hi "
            "  AND closeadj IS NOT NULL AND closeadj > 0"
        ).bindparams(bindparam("t", expanding=True)),
            {"t": syms, "lo": lo, "hi": target}).fetchall()
        for t, d, c in rows:
            if best.get(t) is None or d > best[t]:
                best[t] = d
                out[t] = float(c)
    except Exception as e:  # noqa: BLE001
        log.warning("_prices_asof sharadar leg failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    # FUTURES ('@SYM') read `close`, deliberately. The no-fallback-to-`close` rule exists to stop an
    # ETF being silently DIVIDEND-BLIND (see price_source) -- futures pay no dividends, so `close` IS
    # their total return, and `close_tr` is never populated for them. This also matches how the pods
    # themselves measure: futures_pod and cot_pod both read `close` for '@SYM'. Scoped strictly to the
    # '@' prefix so no equity or ETF can reach this path.
    fut = [s for s in syms if s.startswith("@") and s not in out]
    if fut:
        try:
            rows = conn.execute(text(
                "SELECT symbol, substr(CAST(ts AS text),1,10), close FROM market_price_daily "
                "WHERE symbol IN :t AND region='us' AND close IS NOT NULL AND close > 0 "
                "  AND substr(CAST(ts AS text),1,10) >= :lo AND substr(CAST(ts AS text),1,10) <= :hi"
            ).bindparams(bindparam("t", expanding=True)),
                {"t": fut, "lo": lo, "hi": target}).fetchall()
            bf: dict = {}
            for sy, d, c in rows:
                if bf.get(sy) is None or d > bf[sy]:
                    bf[sy] = d
                    out[sy] = float(c)
        except Exception as e:  # noqa: BLE001
            log.warning("_prices_asof futures leg failed: %s", e)
            try:
                conn.rollback()
            except Exception:
                pass

    missing = [s for s in syms if s not in out and not s.startswith("@")]
    if missing:
        try:
            rows = conn.execute(text(
                "SELECT symbol, substr(CAST(ts AS text),1,10), close_tr FROM market_price_daily "
                "WHERE symbol IN :t AND region='us' AND close_tr IS NOT NULL AND close_tr > 0 "
                "  AND substr(CAST(ts AS text),1,10) >= :lo AND substr(CAST(ts AS text),1,10) <= :hi"
            ).bindparams(bindparam("t", expanding=True)),
                {"t": missing, "lo": lo, "hi": target}).fetchall()
            b2: dict = {}
            for s, d, c in rows:
                if b2.get(s) is None or d > b2[s]:
                    b2[s] = d
                    out[s] = float(c)
        except Exception as e:  # noqa: BLE001
            log.warning("_prices_asof market_price_daily leg failed: %s", e)
            try:
                conn.rollback()
            except Exception:
                pass
    return out


def _weights(conn, anchor: str, model_version: str, book_type: str, region: str = "us") -> dict:
    rows = conn.execute(text(
        "SELECT symbol, weight FROM paper_book_positions WHERE anchor_date=:a AND model_version=:mv "
        "AND book_type=:bt AND region=:r"),
        {"a": anchor, "mv": model_version, "bt": book_type, "r": region}).fetchall()
    return {str(s): float(w) for s, w in rows if w is not None}


def _leg_return(conn, w: dict, anchor: str, mark_date: str) -> tuple:
    """(weighted return, n_priced, priced_weight_share) for one weight vector."""
    if not w:
        return None, 0, 0.0
    px_syms = [s for s in w if not s.startswith("FX_")]
    p0 = _prices_asof(conn, px_syms, anchor)
    p1 = _prices_asof(conn, px_syms, mark_date)

    # FX_<CCY> are PSEUDO-SYMBOLS with no price row anywhere; settlement resolves them through the
    # DEX-based hook, which returns a RETURN rather than a pair of prices. Only ~6 exist, so a
    # per-symbol call is fine here — reusing the settlement path keeps the mark and the seal on one
    # definition of an FX carry return instead of two that could drift.
    fx_ret: dict = {}
    fx_syms = [s for s in w if s.startswith("FX_")]
    if fx_syms:
        h = (datetime.strptime(mark_date, "%Y-%m-%d").date()
             - datetime.strptime(anchor, "%Y-%m-%d").date()).days
        for s in fx_syms:
            try:
                v = fl._fx_fwd_return(conn, s[3:], anchor, h)
                if v is not None:
                    fx_ret[s] = float(v)
            except Exception as e:  # noqa: BLE001
                log.warning("_leg_return FX leg failed for %s: %s", s, e)

    tot = sum(abs(v) for v in w.values()) or 1.0
    r = 0.0
    n = 0
    pw = 0.0
    for s, wt in w.items():
        if s in fx_ret:
            r += wt * fx_ret[s]
            n += 1
            pw += abs(wt)
            continue
        a, b = p0.get(s), p1.get(s)
        if a and b and a > 0:
            r += wt * (b / a - 1.0)
            n += 1
            pw += abs(wt)
    return r, n, pw / tot



def _upsert_sql(conn) -> str:
    """The mark upsert, in one place. A mark is revisable by design (late price corrections), so it
    must UPDATE rather than append — and the flat-book branch and the normal branch must not drift
    apart on that."""
    if conn.engine.dialect.name == "sqlite":
        return ("INSERT OR REPLACE INTO paper_book_daily_marks"
                "(model_version,book_type,anchor_date,mark_date,region,book_return,"
                "benchmark_return,active_return,n_positions,n_priced,priced_weight) "
                "VALUES(:mv,:bt,:a,:d,:r,:br,:bench,:act,:np,:npr,:pw)")
    return ("INSERT INTO paper_book_daily_marks"
            "(model_version,book_type,anchor_date,mark_date,region,book_return,benchmark_return,"
            "active_return,n_positions,n_priced,priced_weight) "
            "VALUES(:mv,:bt,:a,:d,:r,:br,:bench,:act,:np,:npr,:pw) "
            "ON CONFLICT (model_version,book_type,anchor_date,mark_date,region) DO UPDATE SET "
            "book_return=EXCLUDED.book_return, benchmark_return=EXCLUDED.benchmark_return, "
            "active_return=EXCLUDED.active_return, n_priced=EXCLUDED.n_priced, "
            "priced_weight=EXCLUDED.priced_weight")


def mark_book(conn, anchor: str, model_version: str, book_type: str, mark_date: str,
              region: str = "us") -> dict:
    """Price ONE sealed anchor to `mark_date`. Read-only on the seal. Never raises."""
    try:
        if mark_date <= anchor:
            # A mark at or before its own anchor is not a monitoring point, it is a zero dressed up
            # as one. Refuse rather than write a meaningless row.
            return {"ok": False, "error": "mark_date_not_after_anchor",
                    "anchor": anchor, "mark_date": mark_date}
        w = _weights(conn, anchor, model_version, book_type, region)
        if not w:
            return {"ok": False, "error": "no_sealed_weights", "anchor": anchor}
        # A FLAT book (every weight zero) is a legitimate state, not a failure: `long_vol_tail_mt`
        # holds VIXM at weight 0.0 when the tail hedge is stood down, and its return really is zero.
        # Without this branch the gross-weight denominator collapses, priced_weight computes as 0.0,
        # and the book is reported as `unsupported_instrument_class` -- an instrument problem it does
        # not have. Record the zero instead of refusing; a hedge sitting flat is monitoring signal.
        gross = sum(abs(v) for v in w.values())
        if gross <= 1e-12:
            _flat_sql = _upsert_sql(conn)
            conn.execute(text(_flat_sql), {"mv": model_version, "bt": book_type, "a": anchor,
                                           "d": mark_date, "r": region, "br": 0.0, "bench": None,
                                           "act": None, "np": len(w), "npr": 0, "pw": 1.0})
            conn.commit()
            return {"ok": True, "anchor": anchor, "mark_date": mark_date,
                    "model_version": model_version, "book_type": book_type,
                    "book_return": 0.0, "benchmark_return": None, "active_return": None,
                    "flat_book": True, "readout": "FLAT — every sealed weight is zero",
                    "n_positions": len(w), "n_priced": 0, "priced_weight": 1.0}
        # ZERO-BY-CONSTRUCTION GUARD. `mark_date > anchor` above is necessary but NOT sufficient.
        # If the price panel does not extend past the anchor, price-at-anchor and price-at-mark
        # resolve to the SAME row and the return is arithmetically zero whatever the market did.
        #
        # This was live: qv_active_lo / qv_calib_lo / qv_excl_lo were sealed at 2026-07-31 and
        # 2026-08-02 while `sharadar_sep` ended 2026-07-30, and every mark recorded
        # raw=+0.0000 ACTIVE=+0.0000 across 3,006 names with n_priced=3006 and refused=0. The
        # instrument reported full success while measuring nothing.
        #
        # A 0.0000 meaning "no data" is indistinguishable from a 0.0000 meaning "no move", so the
        # only honest outcome is a REFUSAL with a named reason.
        last_px = _last_price_date(conn, [s for s in w if not s.startswith("FX_")])
        if last_px is not None and last_px <= anchor:
            return {"ok": False, "error": "anchor_after_last_price",
                    "anchor": anchor, "mark_date": mark_date, "last_price_date": last_px,
                    "note": ("the price panel does not reach past this book's anchor, so any "
                             "computed return would be zero by construction, not by market")}
        br, n, pw = _leg_return(conn, w, anchor, mark_date)
        if br is None or pw < MIN_PRICED_WEIGHT:
            # DISTINGUISH the two causes; conflating them hides a structural gap behind what looks
            # like a transient data problem. priced_weight == 0 means this mark layer cannot price
            # the book's instrument class AT ALL -- the futures/FX pods hold symbols that live in
            # neither `sharadar_sep` nor `market_price_daily` (settlement reaches them through
            # `_fwd_return_any`'s FX hook, which this batched path does not implement). A partial
            # weight is a genuine coverage shortfall in an otherwise supported book.
            err = ("unsupported_instrument_class" if pw <= 1e-9
                   else "insufficient_price_coverage")
            # NAME the unpriced symbols. "insufficient coverage" alone is not actionable; the actual
            # causes are per-symbol and operational (a stale ETF feed, a never-backfilled close_tr),
            # and an operator needs the tickers to chase, not a ratio.
            _have = _prices_asof(conn, [x for x in w if not x.startswith("FX_")], mark_date)
            _miss = sorted(x for x in w if x not in _have and not x.startswith("FX_"))
            return {"ok": False, "error": err,
                    "unpriced_symbols": _miss[:20],
                    "n_unpriced": len(_miss),
                    "priced_weight": round(pw, 4), "min_required": MIN_PRICED_WEIGHT,
                    "note": ("this mark layer prices equities (sharadar_sep) and ETFs "
                             "(market_price_daily.close_tr) only; futures/FX legs are NOT covered"
                             if pw <= 1e-9 else None),
                    "anchor": anchor, "mark_date": mark_date}

        bench_r = None
        if fl.is_benchmark_relative(book_type):
            bw = _weights(conn, anchor, model_version, fl.bench_book_type(book_type), region)
            if not bw:
                # REFUSE. Publishing `book_return` alone for a benchmark-relative book is publishing
                # market beta — the defect this pair exists to prevent.
                return {"ok": False, "error": "benchmark_not_sealed",
                        "hint": f"seal {fl.bench_book_type(book_type)} for {anchor} first",
                        "anchor": anchor, "book_type": book_type}
            bench_r, _bn, bpw = _leg_return(conn, bw, anchor, mark_date)
            if bench_r is None or bpw < MIN_PRICED_WEIGHT:
                return {"ok": False, "error": "insufficient_benchmark_coverage",
                        "priced_weight": round(bpw, 4), "anchor": anchor}
        active = (br - bench_r) if bench_r is not None else None

        sql = _upsert_sql(conn)
        conn.execute(text(sql), {"mv": model_version, "bt": book_type, "a": anchor, "d": mark_date,
                                 "r": region, "br": br, "bench": bench_r, "act": active,
                                 "np": len(w), "npr": n, "pw": pw})
        conn.commit()
        return {"ok": True, "anchor": anchor, "mark_date": mark_date, "model_version": model_version,
                "book_type": book_type, "book_return": round(br, 6),
                "benchmark_return": None if bench_r is None else round(bench_r, 6),
                "active_return": None if active is None else round(active, 6),
                "readout": ("ACTIVE (book - sector-matched benchmark)"
                            if active is not None else "ABSOLUTE (book is not benchmark-relative)"),
                "n_positions": len(w), "n_priced": n, "priced_weight": round(pw, 4)}
    except Exception as e:  # noqa: BLE001
        log.warning("mark_book(%s,%s,%s) failed: %s", anchor, model_version, book_type, e)
        return {"ok": False, "error": str(e)[:200]}


def mark_all(mark_date: str | None = None, *, model_version: str | None = None,
             region: str = "us") -> dict:
    """Mark every sealed (anchor, model_version, book_type) to `mark_date`. Never raises.

    Benchmark row sets are skipped as marking targets — they are an input to an active return, not a
    book, and marking them would put the market's return in the monitoring table under its own row."""
    mark_date = mark_date or date.today().isoformat()
    out = {"mark_date": mark_date, "marked": 0, "refused": 0, "detail": [],
           "refusals": {}, "refused_detail": []}
    try:
        with fl.get_engine().connect() as conn:
            fl._ensure_book_table(conn)
            q = ("SELECT DISTINCT anchor_date, model_version, book_type FROM paper_book_positions "
                 "WHERE region=:r")
            p = {"r": region}
            if model_version:
                q += " AND model_version=:mv"
                p["mv"] = model_version
            targets = [r for r in conn.execute(text(q), p).fetchall()
                       if not str(r[2]).endswith(fl.BENCH_SUFFIX)]
            for anchor, mv, bt in targets:
                if str(anchor) >= mark_date:
                    continue
                res = mark_book(conn, str(anchor), str(mv), str(bt), mark_date, region)
                if res.get("ok"):
                    out["marked"] += 1
                    out["detail"].append({k: res[k] for k in
                                          ("anchor", "model_version", "book_type", "active_return",
                                           "book_return", "priced_weight")})
                else:
                    out["refused"] += 1
                    key = res.get("error", "unknown")
                    out["refusals"][key] = out["refusals"].get(key, 0) + 1
                    # KEEP THE NAMES. `mark_book` already identifies the unpriced symbols precisely
                    # because a ratio is not actionable — and this loop was discarding them, leaving
                    # only a count. "2 books refused for insufficient_price_coverage" cannot be acted
                    # on; "DBMF and MTUM stopped on 2026-05-22" can. The whole point of naming the
                    # symbols downstream was lost one frame up.
                    out["refused_detail"].append({
                        "anchor": str(anchor), "model_version": str(mv), "book_type": str(bt),
                        "error": key,
                        "unpriced_symbols": res.get("unpriced_symbols"),
                        "n_unpriced": res.get("n_unpriced"),
                        "priced_weight": res.get("priced_weight"),
                    })
    except Exception as e:  # noqa: BLE001
        log.warning("mark_all failed: %s", e)
        out["error"] = str(e)[:200]
    return out
