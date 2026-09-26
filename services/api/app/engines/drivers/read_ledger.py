"""The read ledger (2026-09-11): the product's own forward record.

The public ledger tests the product's research primitive, not a user's private
hold/trim/buy decision. For each priced driver it records what today's price
needs that driver to do, against its own trend and last print, plus a digest
over the claim columns. When the next print lands, the row records whether the
business cleared the bar and, when price data is available, whether the stock's
post-print market window agreed with that driver result. The claim columns are
never edited.

Deterministic, zero LLM, never raises past its entry points.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

TOLERANCE = 0.0025      # a print within a quarter of a point of what was needed is 'at'
MARKET_REACTION_BENCHMARK = "SPY"
MARKET_REACTION_DAYS = 5
MARKET_REACTION_THRESHOLD = 0.01


def digest_of(symbol: str, read_at: str, driver_id: str, price_needs: float, trend: float | None,
              last_print: float | None, last_print_period: str | None, spot: float | None, version: int | None) -> str:
    payload = {"symbol": symbol.upper(), "read_at": read_at, "driver_id": driver_id,
               "price_needs": round(float(price_needs), 6), "trend": None if trend is None else round(float(trend), 6),
               "last_print": None if last_print is None else round(float(last_print), 6),
               "last_print_period": last_print_period, "spot": None if spot is None else round(float(spot), 4),
               "structure_version": version}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def record_reads(conn, symbol: str, version: int | None, table: dict, spot: float | None,
                 region: str = "us", read_at: str | None = None,
                 claim_mode: str = "forward") -> int:
    """Append one row per priced driver for today's read; idempotent per day."""
    sym = symbol.upper()
    day = read_at or date.today().isoformat()
    n = 0
    for did, row in (table.get("drivers") or {}).items():
        if did.startswith("__"):
            continue
        from . import validity as DV
        if not DV.price_needs_allowed(did, row):
            continue
        pi = (row.get("price_implied") or {}).get("value")
        if pi is None:
            continue                       # 'can't reach it alone' is not a claim about the print
        trend_path = (row.get("trend") or {}).get("path") or []
        trend = trend_path[0] if trend_path and trend_path[0] is not None else None
        rep = row.get("reported") or {}
        last, period = rep.get("value"), rep.get("period_end")
        dg = digest_of(sym, day, did, pi, trend, last, period, spot, version)
        try:
            with conn.begin_nested():
                exists = conn.execute(text(
                    "SELECT 1 FROM driver_read_ledger WHERE symbol = :s AND region = :r AND read_at = :d AND driver_id = :i"),
                    {"s": sym, "r": region, "d": day, "i": did}).fetchone()
                if exists:
                    continue
                conn.execute(text("""
                    INSERT INTO driver_read_ledger (symbol, region, read_at, structure_version, driver_id, driver_label, unit, kind,
                        price_needs, trend, last_print, last_print_period, spot, digest, outcome, claim_mode)
                    VALUES (:s, :r, :d, :v, :i, :l, :u, :k, :p, :t, :lp, :lpp, :sp, :dg, 'pending', :mode)"""),
                    {"s": sym, "r": region, "d": day, "v": version, "i": did, "l": row.get("label") or did,
                     "u": row.get("unit"), "k": row.get("kind"), "p": float(pi), "t": trend,
                     "lp": last, "lpp": str(period)[:10] if period else None, "sp": spot, "dg": dg,
                     "mode": "historical_replay" if claim_mode == "historical_replay" else "forward"})
                n += 1
        except Exception as e:
            log.warning("record_reads(%s/%s): %s", sym, did, e)
    if n:
        conn.commit()
    return n


def _next_print(
    obs: list[dict],
    after_period: str | None,
    *,
    after_available_at: str | None = None,
) -> dict | None:
    """The observation for the smallest period strictly after the read's last
    print, chosen the way the read chooses a print (annual first, then source rank)."""
    from .values import _SOURCE_RANK
    later = [o for o in obs if o.get("period_end") and (after_period is None or str(o["period_end"])[:10] > after_period)]
    if after_available_at is not None:
        # A period ending after the prior print can still have been public long
        # before a claim was sealed. Forward scoring is based on availability,
        # not fiscal chronology, and refuses observations without a source date.
        later = [
            o for o in later
            if _day(o.get("dated_at") or o.get("published_at")) is not None
            and str(_day(o.get("dated_at") or o.get("published_at"))) > after_available_at
        ]
    if not later:
        return None
    first = min(str(o["period_end"])[:10] for o in later)
    at = [o for o in later if str(o["period_end"])[:10] == first]
    return min(at, key=lambda o: (0 if o.get("cadence") == "annual" else 1, _SOURCE_RANK.get(o.get("source"), 9)))


def _day(value: Any) -> str | None:
    if not value:
        return None
    s = str(value)[:10]
    try:
        date.fromisoformat(s)
        return s
    except Exception:
        return None


def _day_after(day: str) -> datetime | None:
    try:
        return datetime.combine(date.fromisoformat(day) + timedelta(days=1), time.min, tzinfo=timezone.utc)
    except Exception:
        return None


def _price_on_or_before(conn, symbol: str, region: str, day: str) -> dict[str, Any] | None:
    cutoff = _day_after(day)
    if cutoff is None:
        return None
    try:
        row = conn.execute(text("""
            SELECT ts, close
            FROM market_price_daily
            WHERE symbol = :s AND region = :r AND ts < :cutoff
            ORDER BY ts DESC
            LIMIT 1
        """), {"s": symbol.upper(), "r": region, "cutoff": cutoff}).fetchone()
        if not row or row[1] is None:
            return None
        return {"date": str(row[0])[:10], "close": float(row[1])}
    except Exception as e:
        log.debug("ledger price_on_or_before(%s): %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _price_n_closes_after(conn, symbol: str, region: str, day: str, n: int) -> dict[str, Any] | None:
    start = _day_after(day)
    if start is None:
        return None
    try:
        rows = conn.execute(text("""
            SELECT ts, close
            FROM market_price_daily
            WHERE symbol = :s AND region = :r AND ts >= :start
            ORDER BY ts ASC
            LIMIT :n
        """), {"s": symbol.upper(), "r": region, "start": start, "n": max(1, int(n))}).fetchall()
        if len(rows) < max(1, int(n)):
            return None
        row = rows[-1]
        if row[1] is None:
            return None
        return {"date": str(row[0])[:10], "close": float(row[1])}
    except Exception as e:
        log.debug("ledger price_n_closes_after(%s): %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _event_return(conn, symbol: str, region: str, event_date: str, days: int = MARKET_REACTION_DAYS) -> dict[str, Any]:
    entry = _price_on_or_before(conn, symbol, region, event_date)
    exit_ = _price_n_closes_after(conn, symbol, region, event_date, days)
    if not entry or not exit_:
        return {"status": "pending_market_window" if entry else "no_market_data"}
    p0, p1 = entry.get("close"), exit_.get("close")
    if not p0 or p0 <= 0 or p1 is None:
        return {"status": "no_market_data"}
    return {
        "status": "available",
        "entry_date": entry.get("date"),
        "entry_close": round(float(p0), 4),
        "exit_date": exit_.get("date"),
        "exit_close": round(float(p1), 4),
        "return": round(float(p1) / float(p0) - 1.0, 6),
    }


def _market_classification(outcome: str | None, score_return: float | None) -> str:
    if outcome == "pending":
        return "pending_print"
    if score_return is None:
        return "no_market_data"
    if outcome == "at" or abs(float(score_return)) < MARKET_REACTION_THRESHOLD:
        return "inconclusive"
    if outcome == "above":
        return "confirmed" if score_return > 0 else "business_cleared_market_disagreed"
    if outcome == "below":
        return "confirmed" if score_return < 0 else "business_missed_market_rose"
    return "inconclusive"


def _next_print_event(conn, symbol: str, region: str, driver_id: str, after_period: str | None) -> dict[str, Any] | None:
    try:
        from . import values as V
        return _next_print((V.observations(symbol, conn, region).get(driver_id) or []), after_period)
    except Exception as e:
        log.debug("ledger next_print_event(%s/%s): %s", symbol, driver_id, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _market_reaction(conn, row: dict[str, Any], region: str) -> dict[str, Any]:
    outcome = str(row.get("outcome") or "pending")
    if outcome == "pending":
        return {"status": "pending_print", "classification": "pending_print"}

    symbol = str(row.get("symbol") or "").upper()
    event_date = _day(row.get("next_print_published_at"))
    event_date_source = "source_date" if event_date else None
    if not event_date:
        return {"status": "no_event_date", "classification": "no_market_data"}

    stock = _event_return(conn, symbol, region, event_date)
    if stock.get("status") != "available":
        return {
            "status": stock.get("status") or "no_market_data",
            "classification": "no_market_data",
            "event_date": event_date,
            "event_date_source": event_date_source,
            "window_days": MARKET_REACTION_DAYS,
            "benchmark_symbol": MARKET_REACTION_BENCHMARK,
        }
    bench = _event_return(conn, MARKET_REACTION_BENCHMARK, region, event_date)
    bench_return = bench.get("return") if bench.get("status") == "available" else None
    excess = round(float(stock["return"]) - float(bench_return), 6) if bench_return is not None else None
    score_return = excess if excess is not None else stock.get("return")
    return {
        "status": "scored",
        "event_date": event_date,
        "event_date_source": event_date_source,
        "window_days": MARKET_REACTION_DAYS,
        "entry_date": stock.get("entry_date"),
        "exit_date": stock.get("exit_date"),
        "stock_return": stock.get("return"),
        "benchmark_symbol": MARKET_REACTION_BENCHMARK,
        "benchmark_return": bench_return,
        "excess_return": excess,
        "basis": "benchmark_adjusted" if excess is not None else "absolute",
        "classification": _market_classification(outcome, score_return),
    }


def score_reads(conn, symbol: str, region: str = "us") -> int:
    """Score pending rows without letting later ingestion rewrite chronology.

    A forward row requires a source publication after ``read_at``. Historical
    replay rows intentionally use fiscal-period ordering and are always labeled
    as such by the public API.
    """
    from . import values as V
    sym = symbol.upper()
    try:
        rows = conn.execute(text(
            "SELECT id, driver_id, price_needs, last_print_period, read_at, claim_mode FROM driver_read_ledger "
            "WHERE symbol = :s AND region = :r AND outcome = 'pending'"), {"s": sym, "r": region}).fetchall()
    except Exception:
        conn.rollback()
        return 0
    if not rows:
        return 0
    obs = V.observations(sym, conn, region)
    n = 0
    for rid, did, needs, period, read_at, claim_mode in rows:
        is_forward = (claim_mode or "forward") == "forward"
        nxt = _next_print(
            obs.get(did) or [],
            period,
            after_available_at=_day(read_at) if is_forward else None,
        )
        if nxt is None or nxt.get("value") is None:
            continue
        v = float(nxt["value"])
        outcome = "above" if v > float(needs) + TOLERANCE else "below" if v < float(needs) - TOLERANCE else "at"
        try:
            with conn.begin_nested():
                conn.execute(text(
                    "UPDATE driver_read_ledger SET next_print = :v, next_print_period = :p, next_print_source = :src, "
                    "next_print_published_at = :published, "
                    "outcome = :o, scored_at = :ts WHERE id = :id AND outcome = 'pending'"),
                    {"v": v, "p": str(nxt["period_end"])[:10], "src": nxt.get("source"), "o": outcome,
                     "published": _day(nxt.get("dated_at") or nxt.get("published_at")),
                     "ts": datetime.now(timezone.utc).isoformat(), "id": rid})
            n += 1
        except Exception as e:
            log.warning("score_reads(%s/%s): %s", sym, did, e)
    if n:
        conn.commit()
    return n


def backfill_from_values(conn, region: str = "us") -> dict:
    """Seed the ledger from the latest persisted driver table of each name, so
    the page has rows from the day it ships. Uses each name's newest as_of and
    active version's rows; idempotent."""
    out: dict[str, int] = {}
    try:
        names = conn.execute(text(
            "SELECT symbol, MAX(as_of) FROM driver_values WHERE region = :r GROUP BY symbol"), {"r": region}).fetchall()
    except Exception:
        conn.rollback()
        return {"ok": False}
    for sym, as_of in names:
        rows = conn.execute(text(
            "SELECT driver_id, source, horizon_idx, value, basis_json, model_version FROM driver_values "
            "WHERE symbol = :s AND region = :r AND as_of = :a"), {"s": sym, "r": region, "a": as_of}).fetchall()
        version = max((int(r[5]) for r in rows), default=None)
        rows = [r for r in rows if int(r[5]) == version]
        spot = None
        # Labels come from the structure; the persisted values carry only ids.
        labels: dict[str, str] = {}
        try:
            from .observations import latest_structure
            st = ((latest_structure(conn, str(sym), region) or {}).get("structure") or {})
            for seg in st.get("segments") or []:
                for d in seg.get("drivers") or []:
                    labels[d["id"]] = d.get("label") or d["id"]
            for d in st.get("margin_drivers") or []:
                if isinstance(d, dict) and d.get("id"):
                    labels[d["id"]] = d.get("label") or d["id"]
        except Exception as e:
            log.warning("backfill labels %s: %s", sym, e)
        table: dict[str, dict] = {}
        for did, src, h, val, basis, _v in rows:
            b = basis if isinstance(basis, dict) else (json.loads(basis) if basis else {})
            if did == "__context__":
                spot = float(val) if val else None
                continue
            d = table.setdefault(did, {"label": labels.get(did, did), "reported": {}, "trend": {"path": []}, "price_implied": {}})
            if src == "reported":
                d["reported"] = {
                    "value": val,
                    "period_end": b.get("period_end"),
                    "n_observations": b.get("n_observations"),
                    "source": b.get("source"),
                    "source_ref": b.get("source_ref"),
                    "cadence": b.get("cadence"),
                }
            elif src == "trend" and int(h) == 1:
                d["trend"]["path"] = [val]
            elif src == "price_implied" and int(h) == 1:
                d["price_implied"] = {"value": val}
        out[str(sym)] = record_reads(
            conn, str(sym), version, {"drivers": table}, spot, region,
            read_at=str(as_of)[:10], claim_mode="historical_replay",
        )
    return {"ok": True, "recorded": out}


def _top_drivers(conn, region: str) -> dict[str, str]:
    """Per name, the driver with the largest price move per shock (newest version)."""
    try:
        rows = conn.execute(text(
            "SELECT s.symbol, s.driver_id FROM driver_sensitivities s "
            "JOIN (SELECT symbol, MAX(model_version) AS v FROM driver_sensitivities WHERE region = :r GROUP BY symbol) m "
            "ON m.symbol = s.symbol AND m.v = s.model_version "
            "WHERE s.region = :r AND s.price_up IS NOT NULL AND s.price_down IS NOT NULL "
            "ORDER BY s.symbol, ABS(s.price_up - s.price_down) DESC"), {"r": region}).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    out: dict[str, str] = {}
    for sym, did in rows:
        out.setdefault(str(sym), str(did))
    return out


def public_reads(region: str = "us", limit: int = 500, *, all_drivers: bool = False, include_drafts: bool = False) -> dict:
    """The reads on file, newest first, with their outcomes; the counts; the rule.

    Published by default: names with an ACTIVE structure only (a draft nobody
    reviewed is not a claim to seal in public), and per name the driver the
    price rests on (a per-line inversion on an 8 % segment is a true number and
    a misleading headline). `all_drivers` lists every priced driver."""
    from ...db import get_engine
    from .labels import humanize_label
    try:
        eng = get_engine()
        with eng.connect() as conn:
            active: set[str] | None = None
            if not include_drafts:
                try:
                    active = {str(r[0]) for r in conn.execute(text(
                        "SELECT DISTINCT symbol FROM company_driver_models WHERE region = :r AND status = 'active'"), {"r": region}).fetchall()}
                except Exception:
                    conn.rollback()
                    active = None
            top = {} if all_drivers else _top_drivers(conn, region)
            try:
                for (sym,) in conn.execute(text(
                        "SELECT DISTINCT symbol FROM driver_read_ledger WHERE region = :r AND outcome = 'pending'"),
                        {"r": region}).fetchall():
                    score_reads(conn, sym, region)
            except Exception as e:
                log.warning("public_reads: scoring skipped: %s", e)
                conn.rollback()
            rows = conn.execute(text(
                "SELECT symbol, read_at, structure_version, driver_id, driver_label, unit, kind, price_needs, trend, "
                "last_print, last_print_period, spot, digest, next_print, next_print_period, next_print_source, outcome, scored_at, "
                "claim_mode, next_print_published_at "
                "FROM driver_read_ledger WHERE region = :r ORDER BY read_at DESC, symbol, driver_id LIMIT :n"),
                {"r": region, "n": max(limit, 2000)}).fetchall()
            keys = ["symbol", "read_at", "structure_version", "driver_id", "driver_label", "unit", "kind", "price_needs", "trend",
                    "last_print", "last_print_period", "spot", "digest", "next_print", "next_print_period", "next_print_source", "outcome", "scored_at",
                    "claim_mode", "next_print_published_at"]
            out_rows = []
            for r in rows:
                d = dict(zip(keys, r))
                if active is not None and d["symbol"] not in active:
                    continue
                if not all_drivers and top.get(d["symbol"]) and d["driver_id"] != top[d["symbol"]]:
                    continue
                d["driver_label"] = humanize_label(d.get("driver_label"), d.get("driver_id"))
                d["digest"] = (d["digest"] or "")[:16]
                d["scored_at"] = str(d["scored_at"])[:10] if d["scored_at"] else None
                d["market_reaction"] = _market_reaction(conn, d, region)
                out_rows.append(d)
        out_rows = out_rows[:limit]

        def count_rows(rows_for_mode: list[dict[str, Any]]) -> dict[str, Any]:
            days = {d["read_at"] for d in rows_for_mode}
            by = lambda o: sum(1 for d in rows_for_mode if d["outcome"] == o)
            market = Counter((d.get("market_reaction") or {}).get("classification") for d in rows_for_mode)
            market_scored = sum(1 for d in rows_for_mode if (d.get("market_reaction") or {}).get("status") == "scored")
            return {
                "reads": len(rows_for_mode), "names": len({d["symbol"] for d in rows_for_mode}), "read_days": len(days),
                "pending": by("pending"), "above": by("above"), "below": by("below"), "at": by("at"),
                "first_read": min(days) if days else None, "last_read": max(days) if days else None,
                "market": {
                    "scored": market_scored,
                    "confirmed": int(market.get("confirmed") or 0),
                    "business_cleared_market_disagreed": int(market.get("business_cleared_market_disagreed") or 0),
                    "business_missed_market_rose": int(market.get("business_missed_market_rose") or 0),
                    "inconclusive": int(market.get("inconclusive") or 0),
                    "no_market_data": int(market.get("no_market_data") or 0),
                    "pending_print": int(market.get("pending_print") or 0),
                },
            }

        forward_rows = [d for d in out_rows if (d.get("claim_mode") or "forward") == "forward"]
        replay_rows = [d for d in out_rows if d.get("claim_mode") == "historical_replay"]
        return {
            "ok": True, "region": region, "generated_at": datetime.now(timezone.utc).isoformat(),
            "scope": {"active_only": active is not None, "all_drivers": all_drivers},
            "counts": count_rows(forward_rows),
            "historical_counts": count_rows(replay_rows),
            "rule": {
                "claim": "For each driver the price can be solved for, the read states the rate that driver would have to run at, from today, for today's price to be right, with the others at their own trend. That rate is the claim.",
                "score": "For a forward claim, only a company print published after the sealed read can score the row. Historical replays are labeled separately. The business print is not a stock price, not a verdict; a separate market test records how the stock moved over the following closes, absolute and versus SPY.",
                "seal": "Each row carries a digest over the symbol, the date, the driver, what the price needed, the trend, the last print, the spot and the structure version. Those columns are never edited; the print is written into its own columns when it lands.",
                "not_a_call": "A print above what the price needed does not make the stock a universal buy, and a market move is not a personalized decision score. The public record tests whether the named pressure point mattered.",
                "tolerance": f"'At' means within {TOLERANCE * 100:.2f} points of the rate the price needed.",
            },
            "rows": out_rows,
        }
    except Exception as e:
        log.exception("public_reads failed: %s", e)
        return {"ok": False, "error": str(e)}
