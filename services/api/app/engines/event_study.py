"""Event-study reaction priors — how this stock has *actually* reacted (market-
adjusted) to each catalyst type over the trailing ~2 years.

For every historical earnings report and every material, direct-relevance news
event, we measure the idiosyncratic (stock − SPY) price reaction over a short
window and bucket it by event type. Aggregated, this answers two questions the
Lead Analyst currently guesses at:

  • catalyst sizing  — "Apple has moved a median ±4% idio on regulatory news;
    size the scenario's tariff catalyst against that, not a round number."
  • priced-in detection — "Apple earnings beats were muted 5 of 8 quarters, so
    the next beat is largely discounted."

Deterministic — reuses chart_narrative's reaction math (`_series`,
`compute_event_reaction`) and reads only already-classified data + price
history, so it adds ZERO new LLM/API cost.

Engine contract: entry points return {"ok": bool, ...} and never raise;
per-symbol reads return dict | None.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine
from .chart_narrative import _series, compute_event_reaction

log = logging.getLogger(__name__)

EVENT_STUDY_ENABLED = os.getenv("EVENT_STUDY_ENABLED", "0").lower() in ("1", "true", "yes")
# Minimum events of a given type before we report a prior (avoid 1-sample noise).
_MIN_SAMPLES = int(os.getenv("EVENT_STUDY_MIN_SAMPLES", "3"))
_LOOKBACK_DAYS = int(os.getenv("EVENT_STUDY_LOOKBACK_DAYS", "730"))
# Reaction window (trading days after the event). Defaults to chart_narrative's.
_REACT_DAYS = int(os.getenv("CHART_NARRATIVE_REACT_DAYS", "1"))
# Collapse rare news event_types with < this many samples into "other_news".
_RARE_BUCKET = "other_news"


def _median(xs: list[float]) -> float:
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    n = len(xs)
    if n == 0:
        return 0.0
    mid = n // 2
    return xs[mid] if n % 2 else (xs[mid - 1] + xs[mid]) / 2.0


def _start_iso(lookback_days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=lookback_days)).date().isoformat()


def _gather_events(conn, symbol: str, start_iso: str) -> list[tuple[str, str]]:
    """Return [(event_date, event_type)] for earnings + direct material news
    over the window. event_type is 'earnings' or the news_events.event_type."""
    sym = symbol.upper()
    is_sqlite = conn.engine.dialect.name == "sqlite"
    out: list[tuple[str, str]] = []

    # ---- earnings (reported_at is the market-reaction date) ----
    date_expr = ("COALESCE(reported_at, period_end)" if is_sqlite
                 else "COALESCE(reported_at::date, period_end::date)")
    try:
        rows = conn.execute(text(f"""
            SELECT {date_expr} AS d
            FROM earnings_actuals
            WHERE symbol = :sym AND {date_expr} >= :start
        """), {"sym": sym, "start": start_iso}).fetchall()
        for r in rows:
            d = str(r[0])[:10] if r[0] else None
            if d:
                out.append((d, "earnings"))
    except Exception as e:
        log.debug("event_study earnings(%s): %s", sym, e)

    # ---- direct, material news events (published_at is the reaction date) ----
    try:
        rows = conn.execute(text("""
            SELECT a.published_at AS d, e.event_type AS et
            FROM news_event_symbol_link l
            JOIN news_events e ON e.article_id = l.article_id
            JOIN news_articles_raw a ON a.id = l.article_id
            WHERE l.symbol = :sym
              AND l.relevance = 'direct'
              AND e.is_material = 1
              AND a.published_at >= :start
        """), {"sym": sym, "start": start_iso}).fetchall()
        for r in rows:
            d = str(r[0])[:10] if r[0] else None
            et = (r[1] or "other").strip().lower() or "other"
            if d:
                out.append((d, et))
    except Exception as e:
        log.debug("event_study news(%s): %s", sym, e)

    return out


def compute_reaction_priors(symbol: str, region: str = "us",
                            lookback_days: int | None = None) -> dict:
    """Per-symbol event-study. Returns
    {ok, symbol, region, n_events, computed_at,
     priors: {event_type: {n, median_abs_idio_pct, median_signed_idio_pct,
                           drove_rate, muted_rate}}}.
    Never raises. priors is {} when there's no usable history."""
    sym = (symbol or "").strip().upper()
    reg = (region or "us").strip().lower()
    base = {"ok": True, "symbol": sym, "region": reg, "n_events": 0,
            "computed_at": datetime.now(timezone.utc).isoformat(), "priors": {}}
    if not sym:
        return base
    lb = int(lookback_days or _LOOKBACK_DAYS)
    try:
        s = _series(sym, reg, lb)
        if s is None:
            return base
        dates, r_idio = s["dates"], s["r_idio"]

        eng = get_engine()
        with eng.connect() as conn:
            events = _gather_events(conn, sym, _start_iso(lb))
        if not events:
            return base

        # bucket signed/abs reactions + class counts per event_type
        buckets: dict[str, dict] = {}
        n_used = 0
        for d, et in events:
            rc = compute_event_reaction(dates, r_idio, d, _REACT_DAYS)
            if rc is None:
                continue
            react, cls = rc
            n_used += 1
            b = buckets.setdefault(et, {"signed": [], "drove": 0, "muted": 0})
            b["signed"].append(react)
            if cls == "drove":
                b["drove"] += 1
            elif cls == "muted":
                b["muted"] += 1

        # collapse rare news types (not earnings) into one bucket
        merged: dict[str, dict] = {}
        for et, b in buckets.items():
            key = et if (et == "earnings" or len(b["signed"]) >= _MIN_SAMPLES) else _RARE_BUCKET
            m = merged.setdefault(key, {"signed": [], "drove": 0, "muted": 0})
            m["signed"].extend(b["signed"])
            m["drove"] += b["drove"]
            m["muted"] += b["muted"]

        priors: dict[str, dict] = {}
        for et, b in merged.items():
            n = len(b["signed"])
            if n < _MIN_SAMPLES:
                continue
            signed = b["signed"]
            priors[et] = {
                "n": n,
                "median_abs_idio_pct": round(_median([abs(x) for x in signed]), 2),
                "median_signed_idio_pct": round(_median(signed), 2),
                "drove_rate": round(b["drove"] / n, 2),
                "muted_rate": round(b["muted"] / n, 2),
            }

        base["n_events"] = n_used
        base["priors"] = priors
        return base
    except Exception as e:
        log.warning("compute_reaction_priors(%s) failed: %s", sym, e)
        return base


def _persist(conn, symbol: str, region: str, priors: dict, computed_at: str) -> None:
    sym = symbol.upper()
    reg = region.lower()
    # replace this symbol's rows wholesale (priors recomputed from scratch)
    conn.execute(text(
        "DELETE FROM reaction_priors WHERE symbol = :s AND region = :r"
    ), {"s": sym, "r": reg})
    for et, p in (priors or {}).items():
        conn.execute(text("""
            INSERT INTO reaction_priors
              (symbol, region, event_type, n, median_abs_idio_pct,
               median_signed_idio_pct, drove_rate, muted_rate, computed_at)
            VALUES (:s, :r, :et, :n, :ma, :ms, :dr, :mu, :ts)
        """), {"s": sym, "r": reg, "et": et, "n": p["n"],
               "ma": p["median_abs_idio_pct"], "ms": p["median_signed_idio_pct"],
               "dr": p["drove_rate"], "mu": p["muted_rate"], "ts": computed_at})


def run_reaction_priors(symbols: list[str], region: str = "us") -> dict:
    """Batch entry point (scheduler / backfill). Computes + persists priors for
    each symbol. Always returns {"ok": bool, ...}. Never raises."""
    if not EVENT_STUDY_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    syms = [s.strip().upper() for s in (symbols or []) if s and s.strip()]
    if not syms:
        return {"ok": True, "count": 0}
    written = 0
    try:
        eng = get_engine()
        for sym in syms:
            res = compute_reaction_priors(sym, region)
            if not res.get("priors"):
                continue
            try:
                with eng.connect() as conn:
                    _persist(conn, sym, region, res["priors"], res["computed_at"])
                    conn.commit()
                written += 1
            except Exception as e:
                log.warning("run_reaction_priors persist(%s) failed: %s", sym, e)
        return {"ok": True, "count": written}
    except Exception as e:
        log.exception("run_reaction_priors failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_reaction_priors(symbol: str, region: str = "us") -> dict | None:
    """Per-symbol read for the quant briefing. Returns
    {event_type: {n, median_abs_idio_pct, median_signed_idio_pct, drove_rate,
    muted_rate}} or None. Never raises."""
    sym = (symbol or "").strip().upper()
    reg = (region or "us").strip().lower()
    if not sym:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT event_type, n, median_abs_idio_pct, median_signed_idio_pct,
                       drove_rate, muted_rate
                FROM reaction_priors
                WHERE symbol = :s AND region = :r
                ORDER BY n DESC
            """), {"s": sym, "r": reg}).fetchall()
        if not rows:
            return None
        return {r[0]: {"n": r[1], "median_abs_idio_pct": r[2],
                       "median_signed_idio_pct": r[3], "drove_rate": r[4],
                       "muted_rate": r[5]} for r in rows}
    except Exception as e:
        log.debug("fetch_reaction_priors(%s) failed: %s", sym, e)
        return None
