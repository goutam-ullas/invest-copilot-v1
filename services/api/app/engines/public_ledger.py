# app/engines/public_ledger.py
"""The public ledger (2026-09-11): every engine view, timestamped and sealed
before its outcome exists, scored at 3, 6 and 12 months against the stock's
own return and the S&P 500, with the misses beside the hits.

This is a page over data already on file, not a new system: the views live
in `analyst_predictions`, the write-once digests in `ledger_seal_commitments`
(scope = symbol, anchor = publish date), and the hit rule is the one
`track_record_engine` publishes. Nothing here is an accuracy claim: the
counts are shown, and a rate is stated only once a horizon holds enough
evaluated views (`SAMPLE_FLOOR`) — until then the page says so.

Deterministic, zero LLM, never raises.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import track_record_engine as TR

log = logging.getLogger(__name__)

SAMPLE_FLOOR = 30          # evaluated views at a horizon before any rate is stated
STALE_DAYS = 30            # a symbol whose latest view is older than this is 'stale'
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_TTL_S = 600
VERDICT_LEDGER = "verdict"


def _seals(conn, region: str) -> dict[tuple[str, str], dict]:
    """(symbol, anchor_date) -> {digest, committed_at} for every sealed verdict."""
    try:
        rows = conn.execute(text(
            "SELECT scope, anchor_date, committed_digest, committed_at FROM ledger_seal_commitments "
            "WHERE ledger = :l"), {"l": VERDICT_LEDGER}).fetchall()
    except Exception:
        conn.rollback()
        return {}
    out: dict[tuple[str, str], dict] = {}
    for scope, anchor, digest, at in rows:
        out[(str(scope or "").upper(), str(anchor or "")[:10])] = {
            "digest": (digest or "")[:16], "committed_at": str(at) if at else None}
    return out


import bisect
import math

SCORED_VIEWS = ("POSITIVE", "NEGATIVE", "NEUTRAL")


def _series(conn, symbols: list[str], since: datetime) -> dict[str, tuple[list[str], list[float]]]:
    """Closes per symbol from `since`, in one query, for bisecting 'first close
    at or after a date'. The row-by-row version took 6.5 s on 2,339 views."""
    out: dict[str, tuple[list[str], list[float]]] = {}
    if not symbols:
        return out
    try:
        params = {f"s{i}": sym for i, sym in enumerate(symbols)}
        placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
        rows = conn.execute(text(
            f"SELECT symbol, ts, close FROM market_price_daily WHERE region = 'us' AND symbol IN ({placeholders}) "
            f"AND ts >= :since AND close IS NOT NULL ORDER BY symbol, ts"),
            {**params, "since": since.isoformat()}).fetchall()
    except Exception:
        conn.rollback()
        return out
    for sym, ts, close in rows:
        d = str(ts)[:10]
        entry = out.setdefault(str(sym).upper(), ([], []))
        entry[0].append(d)
        entry[1].append(float(close))
    return out


def _at_or_after(series: dict, symbol: str, ts: datetime) -> float | None:
    entry = series.get(symbol.upper())
    if not entry:
        return None
    dates, closes = entry
    i = bisect.bisect_left(dates, ts.date().isoformat())
    return closes[i] if i < len(closes) else None


def _fetch_all(conn, region: str) -> list[dict]:
    """Every view on file, newest first, with the prices the scoring needs.
    `track_record_engine._fetch_predictions` returns only views old enough to
    score at a horizon; the ledger lists the pending ones too."""
    rows = conn.execute(text(
        "SELECT symbol, sector, run_ts, predicted_view, predicted_target, conviction, "
        "actual_price_3m, actual_price_6m, actual_price_12m FROM analyst_predictions "
        "WHERE region = :r ORDER BY run_ts DESC"), {"r": region}).fetchall()
    recs = []
    for r in rows:
        run_ts = TR._coerce_dt(r[2])
        if run_ts is None:
            continue
        if run_ts.tzinfo is None:
            run_ts = run_ts.replace(tzinfo=timezone.utc)
        recs.append((r, run_ts))
    if not recs:
        return []
    earliest = min(ts for _, ts in recs)
    symbols = sorted({str(r[0]).upper() for r, _ in recs} | {"SPY"})
    series = _series(conn, symbols, earliest - timedelta(days=3))
    out: list[dict] = []
    for r, run_ts in recs:
        sym = str(r[0]).upper()
        out.append({
            "symbol": sym, "sector": r[1], "run_ts": run_ts,
            "predicted_view": (r[3] or "").upper(), "predicted_target": r[4], "conviction": r[5],
            "actual": {"3mo": r[6], "6mo": r[7], "12mo": r[8]},
            "entry_price": _at_or_after(series, sym, run_ts), "sp_entry_price": _at_or_after(series, "SPY", run_ts),
            "sp_actual": {h: _at_or_after(series, "SPY", run_ts + timedelta(days=TR._calendar_offset_for(h))) for h in TR._HORIZONS},
        })
    return out


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% interval for a proportion; None below two observations."""
    if n < 2:
        return None
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _status(rec: dict, horizon: str, now: datetime) -> dict[str, Any]:
    due = rec["run_ts"] + timedelta(days=TR._calendar_offset_for(horizon))
    pred = TR._Pred(
        symbol=rec["symbol"], sector=rec["sector"], run_ts=rec["run_ts"],
        predicted_view=rec["predicted_view"], predicted_target=rec["predicted_target"],
        conviction=rec["conviction"], entry_price=rec["entry_price"],
        actual_price=rec["actual"].get(horizon), sp_entry_price=rec["sp_entry_price"],
        sp_actual_price=rec["sp_actual"].get(horizon),
    )
    if rec["predicted_view"] not in SCORED_VIEWS:
        # The earlier engine wrote Buy / Hold / Sell. Those views are listed,
        # and not scored: the published rule is for the three-way view.
        return {"state": "unscored", "due": due.date().isoformat(), "reason": "earlier vocabulary"}
    hit = TR._is_hit(pred)
    if hit is not None:
        return {"state": "hit" if hit else "miss", "return_pct": pred.return_pct,
                "sp_return_pct": pred.sp_return_pct, "due": due.date().isoformat()}
    if due > now:
        return {"state": "pending", "due": due.date().isoformat()}
    return {"state": "unpriced", "due": due.date().isoformat(), "reason": "no price on file for the horizon"}


def public_ledger(region: str = "us", limit: int = 300, _now: datetime | None = None) -> dict:
    """Every view on file, newest first, with its seal and its status at each
    horizon; the counts; the rule; and whether any rate may be stated yet."""
    key = f"{region}:{limit}"
    now = _now or datetime.now(timezone.utc)
    cached = _CACHE.get(key)
    if cached and _now is None and time.time() - cached[0] < _CACHE_TTL_S:
        return cached[1]
    try:
        eng = get_engine()
        by_key: dict[tuple[str, str], dict] = {}
        with eng.connect() as conn:
            seals = _seals(conn, region)
            for rec in _fetch_all(conn, region):
                k = (rec["symbol"], rec["run_ts"].isoformat())
                if k in by_key:
                    continue
                seal = seals.get((rec["symbol"], rec["run_ts"].date().isoformat()))
                by_key[k] = {
                    "symbol": rec["symbol"], "sector": rec["sector"], "published": rec["run_ts"].isoformat(),
                    "view": rec["predicted_view"], "conviction": rec["conviction"],
                    "target": rec["predicted_target"], "entry_price": rec["entry_price"],
                    "benchmark": "SPY",
                    "sealed": seal is not None, "seal": seal,
                    "horizons": {h: _status(rec, h, now) for h in TR._HORIZONS},
                }

        rows = sorted(by_key.values(), key=lambda r: r["published"], reverse=True)
        # Superseded: a newer view on the same name exists. Stale: the name's
        # newest view is older than STALE_DAYS. Both are labels, not exclusions.
        newest: dict[str, str] = {}
        for r in rows:
            newest.setdefault(r["symbol"], r["published"])
        for r in rows:
            r["superseded"] = r["published"] != newest[r["symbol"]]
            latest = datetime.fromisoformat(newest[r["symbol"]])
            r["stale"] = (not r["superseded"]) and (now - latest).days > STALE_DAYS

        sealed_at = [r["seal"]["committed_at"] for r in rows if r["sealed"] and r["seal"] and r["seal"].get("committed_at")]
        counts: dict[str, Any] = {
            "views": len(rows), "sealed": sum(1 for r in rows if r["sealed"]),
            "sealing_since": min(sealed_at)[:10] if sealed_at else None,
            "legacy_views": sum(1 for r in rows if r["view"] not in SCORED_VIEWS),
            "symbols": len(newest), "superseded": sum(1 for r in rows if r["superseded"]),
            "stale": sum(1 for r in rows if r["stale"]),
            "by_view": {}, "by_horizon": {},
        }
        for r in rows:
            counts["by_view"][r["view"]] = counts["by_view"].get(r["view"], 0) + 1
        for horizon in TR._HORIZONS:
            states = [r["horizons"].get(horizon, {}).get("state") for r in rows]
            evaluated = sum(1 for s in states if s in ("hit", "miss"))
            hits = sum(1 for s in states if s == "hit")
            interval = wilson(hits, evaluated) if evaluated >= SAMPLE_FLOOR else None
            counts["by_horizon"][horizon] = {
                "evaluated": evaluated, "hit": hits, "miss": evaluated - hits,
                "pending": sum(1 for s in states if s == "pending"),
                "unpriced": sum(1 for s in states if s == "unpriced"),
                "unscored": sum(1 for s in states if s == "unscored"),
                "sample_floor": SAMPLE_FLOOR,
                "rate_stated": evaluated >= SAMPLE_FLOOR,
                "hit_rate": (hits / evaluated) if evaluated >= SAMPLE_FLOOR else None,
                "hit_rate_interval": list(interval) if interval else None,
            }
        misses = [
            {"symbol": r["symbol"], "published": r["published"], "view": r["view"],
             "horizon": h, **{k: v for k, v in st.items() if k != "state"}}
            for r in rows for h, st in r["horizons"].items() if st.get("state") == "miss"
        ]
        result = {
            "ok": True, "region": region, "generated_at": now.isoformat(),
            "counts": counts,
            "rule": {
                "positive_hit": f"up at least {TR.POSITIVE_THRESHOLD * 100:.0f}% over the horizon",
                "negative_hit": f"down at least {abs(TR.NEGATIVE_THRESHOLD) * 100:.0f}% over the horizon",
                "neutral_hit": f"within ±{TR.NEUTRAL_BAND_HIGH * 100:.0f}% over the horizon",
                "benchmark": "S&P 500 (SPY) over the same days, shown beside every scored view",
                "seal": "Each view is hashed and timestamped on the day it is published, before any outcome exists; the digest is shown and the original commitment is never overwritten.",
                "withdrawn": "Views are never withdrawn or edited. A later view on the same name supersedes it; the earlier one stays and is still scored.",
                "legacy": "Views from the earlier engine were written as Buy, Hold or Sell. They are listed and not scored; the rule above is for the three-way view.",
                "interval": "A stated rate carries its 95% interval (Wilson); the interval is the claim, the point is the centre of it.",
                "sample_floor": SAMPLE_FLOOR,
            },
            "misses": misses[:200],
            "rows": rows[:limit],
            "truncated": len(rows) > limit,
        }
        if _now is None:
            _CACHE[key] = (time.time(), result)
        return result
    except Exception as e:
        log.exception("public_ledger failed: %s", e)
        return {"ok": False, "error": str(e)}
